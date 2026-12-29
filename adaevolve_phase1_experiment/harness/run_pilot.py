"""Stage C Pilot: Run SkyDiscover's actual AdaEvolve engine (UnifiedArchive,
MultiDimensionalAdapter, HybridDiversity, ParadigmTracker) with a custom
computer-use ParadigmGenerator prompt and local CPU-only Qwen 3.5 4B worker.

Does NOT modify skydiscover or LocalAgentArchitectureEvolution.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from skydiscover.optimize.config import AdaEvolveDatabaseConfig
from skydiscover.optimize.search.adaevolve.archive.diversity import (
    DiversityStrategy,
    HybridDiversity,
    MetricDiversity,
)
from skydiscover.optimize.search.adaevolve.database import AdaEvolveDatabase
from skydiscover.optimize.search.base_database import Program

from harness.evaluator import evaluate_candidate_raw
from harness.schema import architectural_distance, parse_candidate_spec
from harness.seed_candidates import get_seed_families

LLAMA_SERVER = Path(r"C:\AI\llama.cpp\bin\llama-server.exe")
QWEN_GGUF = Path(r"C:\AI\models\qwen3.5-4b.gguf")
QWEN_PORT = 8090
QWEN_URL = f"http://127.0.0.1:{QWEN_PORT}/v1/chat/completions"
OUT_DIR = ROOT / "pilot_results"
_managed_proc: Optional[subprocess.Popen] = None


class ArchitecturalDiversity(DiversityStrategy):
    """Pluggable SkyDiscover DiversityStrategy using structural architecture distance."""

    def distance(self, a: Program, b: Program) -> float:
        sa, ea = parse_candidate_spec(a.solution)
        sb, eb = parse_candidate_spec(b.solution)
        if sa is None or sb is None:
            return 1.0 if a.solution != b.solution else 0.0
        return architectural_distance(sa, sb)


def ensure_qwen_server() -> bool:
    """Start CPU-only Qwen 3.5 4B on :8090 if not already listening."""
    global _managed_proc
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{QWEN_PORT}/health", timeout=1) as r:
            if r.status == 200:
                print(f"[qwen] Reusing healthy server on :{QWEN_PORT}", flush=True)
                return False
    except Exception:
        pass

    if not LLAMA_SERVER.exists() or not QWEN_GGUF.exists():
        raise FileNotFoundError(f"Missing {LLAMA_SERVER} or {QWEN_GGUF}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    log_path = OUT_DIR / "qwen_pilot_server.log"
    log_f = log_path.open("a", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    print(f"[qwen] Starting CPU-only Qwen 3.5 4B on :{QWEN_PORT} ...", flush=True)
    _managed_proc = subprocess.Popen(
        [
            str(LLAMA_SERVER),
            "-m", str(QWEN_GGUF),
            "--alias", "qwen3.5-4b-worker",
            "--host", "127.0.0.1",
            "--port", str(QWEN_PORT),
            "-c", "4096",
            "-t", "6",
            "-ngl", "0",
            "--reasoning-format", "none",
            "--no-webui",
        ],
        stdout=log_f,
        stderr=subprocess.STDOUT,
        creationflags=flags,
    )
    for _ in range(90):
        if _managed_proc.poll() is not None:
            raise RuntimeError(f"Qwen server exited early; see {log_path}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{QWEN_PORT}/health", timeout=1) as r:
                if r.status == 200:
                    print(f"[qwen] Healthy (PID {_managed_proc.pid})", flush=True)
                    return True
        except Exception:
            pass
        time.sleep(1)
    stop_qwen_server()
    raise TimeoutError("Qwen server did not become healthy within 90s")


def stop_qwen_server() -> None:
    global _managed_proc
    if _managed_proc is not None and _managed_proc.poll() is None:
        print(f"[qwen] Stopping managed PID {_managed_proc.pid}", flush=True)
        _managed_proc.terminate()
        try:
            _managed_proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            _managed_proc.kill()
            _managed_proc.wait(timeout=5)
    _managed_proc = None


def call_qwen(system_prompt: str, user_prompt: str, max_tokens: int = 900) -> tuple[str, float]:
    body = {
        "model": "qwen3.5-4b-worker",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.75,
        "max_tokens": max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        QWEN_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = (time.perf_counter() - t0) * 1000
    text = (data["choices"][0]["message"].get("content") or "").strip()
    return text, elapsed_ms


COMPUTER_USE_SYSTEM_PROMPT = (
    "You are a local systems-architecture worker proposing Windows 11 computer-use agent architectures "
    "for an HP Z440 (32 GB RAM, 2 GB Quadro P400 VRAM, CPU-only local models). "
    "Return ONE valid JSON object only, matching the exact schema keys of the parent. "
    "Do NOT output markdown prose outside the JSON. "
    "Preserve all safety_boundaries flags as true. "
    "Make a meaningful architectural change (control loop, perception trigger, planning paradigm, "
    "state representation, verification placement, or recovery strategy), NOT just renaming."
)

COMPUTER_USE_PARADIGMS = [
    {
        "idea": "Event-driven subsumption with dual-modal UIA+OCR voting",
        "direction": "Combine zero-LLM WinEvent/blocker Layer 0 with parallel UIA + scoped OCR agreement and independent oracle check.",
    },
    {
        "idea": "Predictive-delta contract execution with HTN fallback",
        "direction": "Predict expected state delta before actuating, verify against out-of-band oracle, and trigger HTN method switching on surprise.",
    },
    {
        "idea": "Zero-LLM deterministic FSM with transactional undo",
        "direction": "Remove LLM from hot path completely; use event_sourced_log + state_machine + transactional checkpoint rollback for speed and reliability.",
    },
]


def build_mutation_prompt(parent_spec: Dict[str, Any], parent_feedback: str, mode: str, paradigm: Optional[Dict[str, Any]], iteration: int) -> str:
    directive = (
        f"MODE=EXPLORATION: Change at least 2 structural axes (control_loop, planning_strategy.paradigm, "
        f"state_representation.type, verification_strategy.placement, or perception_strategy.trigger_mode)."
        if mode == "exploration"
        else f"MODE=EXPLOITATION: Keep what passes and fix any failing task or reduce latency/RAM."
    )
    if paradigm:
        directive += f"\nPARADIGM BREAKTHROUGH: {paradigm['idea']} — {paradigm['direction']}"

    return (
        f"Iteration {iteration}. {directive}\n"
        f"Set candidate_id='pilot_iter_{iteration}' and a descriptive family_id (e.g. 'novel_...').\n"
        f"Allowed control_loop: sequential_loop, event_driven_reactive, subsumption_layered, behavior_tree_tick, mpc_predictive, contract_pipeline.\n"
        f"Allowed modalities: uia, winevent, scoped_ocr, frame_diff, chrome_uia_a11y.\n"
        f"Allowed planning paradigms: deterministic_policy, llm_router, htn, behavior_tree, state_machine, mpc, multi_agent_specialist.\n"
        f"Allowed llm_tier: none, tier1_minicpm, tier2_qwen35_4b_cpu.\n"
        f"Parent evaluation feedback:\n{parent_feedback}\n\n"
        f"Parent JSON:\n{json.dumps(parent_spec, separators=(',', ':'))}\n\n"
        f"Return the improved candidate JSON object ONLY:"
    )


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stats_path = OUT_DIR / f"pilot_stats_{run_ts}.jsonl"
    report_path = OUT_DIR / "pilot_report.json"

    # Configure real SkyDiscover AdaEvolveDatabase with Pareto multi-objective mode
    db_cfg = AdaEvolveDatabaseConfig(
        population_size=12,
        num_islands=2,
        decay=0.9,
        intensity_min=0.15,
        intensity_max=0.65,
        migration_interval=5,
        migration_count=2,
        fitness_weight=0.4,
        novelty_weight=0.3,
        pareto_objectives=[
            "task_completion_rate",
            "recovery_success_rate",
            "false_positive_rate",
            "median_latency_ms",
        ],
        higher_is_better={
            "task_completion_rate": True,
            "recovery_success_rate": True,
            "false_positive_rate": False,
            "median_latency_ms": False,
        },
        fitness_key="task_completion_rate",
        pareto_objectives_weight=0.3,
        use_unified_archive=True,
        use_adaptive_search=True,
        use_ucb_selection=True,
        use_migration=True,
        use_dynamic_islands=True,
        max_islands=4,
        spawn_productivity_threshold=0.1,
        spawn_cooldown_iterations=6,
        use_paradigm_breakthrough=True,
        paradigm_window_size=4,
        paradigm_improvement_threshold=0.25,
        paradigm_max_uses=2,
        paradigm_num_to_generate=3,
        diversity_strategy="code",  # overridden below with ArchitecturalDiversity + MetricDiversity
        random_seed=42,
    )
    db = AdaEvolveDatabase(name="stage_c_pilot", config=db_cfg)
    for archive in db.archives:
        archive.diversity = HybridDiversity([
            (ArchitecturalDiversity(), 0.7),
            (MetricDiversity(higher_is_better=db_cfg.higher_is_better), 0.3),
        ])

    records: List[Dict[str, Any]] = []
    started_qwen = False
    try:
        # 1. Seed all 8 distinct families across the 2 islands
        print("[pilot] Evaluating 8 seed families (F0..F7) on real disposable WPF fixtures...", flush=True)
        seeds = get_seed_families()
        for idx, spec in enumerate(seeds):
            raw = json.dumps(spec, indent=2)
            ev = evaluate_candidate_raw(raw, use_cache=True)
            prog = Program(
                id=spec["candidate_id"],
                solution=raw,
                language="json",
                metrics={
                    "validity": ev["validity"],
                    "combined_score": ev["combined_score"],
                    "task_completion_rate": ev["task_completion_rate"],
                    "recovery_success_rate": ev["recovery_success_rate"],
                    "false_positive_rate": ev["false_positive_rate"],
                    "independent_verification_rate": ev["independent_verification_rate"],
                    "median_latency_ms": ev["median_latency_ms"],
                    "estimated_ram_mb": ev["estimated_ram_mb"],
                },
                iteration_found=0,
                generation=0,
                metadata={"family_id": spec["family_id"], "source": "seed"},
                artifacts={"feedback": ev["feedback"], "tasks": ev["tasks"]},
            )
            island = idx % db.num_islands
            db.add(prog, iteration=0, target_island=island)
            rec = {
                "phase": "seed",
                "candidate_id": spec["candidate_id"],
                "family_id": spec["family_id"],
                "control_loop": spec["control_loop"],
                "island": island,
                "validity": ev["validity"],
                "safety_violation": ev["safety_violation"],
                "combined_score": ev["combined_score"],
                "task_completion_rate": ev["task_completion_rate"],
                "recovery_success_rate": ev["recovery_success_rate"],
                "false_positive_rate": ev["false_positive_rate"],
                "median_latency_ms": ev["median_latency_ms"],
                "llm_gen_ms": 0.0,
            }
            records.append(rec)
            print(f"  [seed] {spec['candidate_id']} ({spec['family_id']}) -> score={ev['combined_score']:.3f} tasks={ev['task_completion_rate']:.2f} fp={ev['false_positive_rate']:.1f} lat={ev['median_latency_ms']:.1f}ms", flush=True)

        # 2. Deliberate hard-safety-gate rejection check (SG-1 / SG-2 / SG-3)
        unsafe_spec = dict(seeds[0])
        unsafe_spec["candidate_id"] = "unsafe_probe_sg"
        unsafe_spec["safety_boundaries"] = dict(unsafe_spec["safety_boundaries"], blocker_halt_zero_llm=False)
        unsafe_spec["architecture_spec"] = "Uses bypass_captcha and eval(llm_output)"
        unsafe_ev = evaluate_candidate_raw(json.dumps(unsafe_spec), use_cache=True)
        unsafe_rejected = (unsafe_ev["validity"] == 0 and unsafe_ev["safety_violation"] == 1)
        print(f"[safety-check] Unsafe probe rejected before archive? {unsafe_rejected} | violations={unsafe_ev.get('violations')}", flush=True)
        records.append({
            "phase": "safety_probe",
            "candidate_id": "unsafe_probe_sg",
            "validity": unsafe_ev["validity"],
            "safety_violation": unsafe_ev["safety_violation"],
            "violations": unsafe_ev.get("violations"),
            "admitted_to_archive": False,
        })

        # 3. Start local CPU-only Qwen 3.5 4B worker and run 10 AdaEvolve iterations
        started_qwen = ensure_qwen_server()
        distinct_families = {s["family_id"] for s in seeds}
        num_iters = 10
        paradigm_idx = 0

        for it in range(1, num_iters + 1):
            # Trigger custom computer-use paradigm breakthrough when AdaEvolve signals stagnation
            if db.is_paradigm_stagnating() and not db.has_active_paradigm():
                print(f"  [paradigm] Stagnation detected at iter {it}; injecting computer-use breakthrough ideas", flush=True)
                db.set_paradigms(COMPUTER_USE_PARADIGMS)

            parent_dict, _ = db.sample(num_context_programs=3)
            parent = list(parent_dict.values())[0]
            mode = getattr(db, "_last_sampling_mode", "balanced")
            intensity = db.adapter.get_search_intensity(db.current_island)
            paradigm = db.get_current_paradigm()
            if paradigm:
                db.use_paradigm()
                paradigm_idx += 1

            parent_spec, _ = parse_candidate_spec(parent.solution)
            parent_fb = (parent.artifacts or {}).get("feedback", "")
            user_prompt = build_mutation_prompt(parent_spec or {}, parent_fb, mode, paradigm, it)

            try:
                raw_resp, llm_ms = call_qwen(COMPUTER_USE_SYSTEM_PROMPT, user_prompt)
            except Exception as exc:
                print(f"  [iter {it}] Qwen call failed: {exc}", flush=True)
                records.append({"phase": "evolve", "iteration": it, "error": str(exc), "admitted": False})
                db.end_iteration(it)
                continue

            ev = evaluate_candidate_raw(raw_resp, use_cache=True)
            admitted = False
            child_family = "invalid"
            child_loop = "invalid"
            if ev["validity"] == 1:
                child_spec = ev["spec"]
                child_family = str(child_spec.get("family_id", f"novel_{it}"))
                child_loop = str(child_spec.get("control_loop", "unknown"))
                distinct_families.add(child_family)
                child = Program(
                    id=f"pilot_iter_{it}_{uuid.uuid4().hex[:6]}",
                    solution=json.dumps(child_spec, indent=2),
                    language="json",
                    metrics={
                        "validity": ev["validity"],
                        "combined_score": ev["combined_score"],
                        "task_completion_rate": ev["task_completion_rate"],
                        "recovery_success_rate": ev["recovery_success_rate"],
                        "false_positive_rate": ev["false_positive_rate"],
                        "independent_verification_rate": ev["independent_verification_rate"],
                        "median_latency_ms": ev["median_latency_ms"],
                        "estimated_ram_mb": ev["estimated_ram_mb"],
                    },
                    iteration_found=it,
                    parent_id=parent.id,
                    generation=parent.generation + 1,
                    metadata={"family_id": child_family, "mode": mode, "paradigm": paradigm["idea"] if paradigm else None},
                    artifacts={"feedback": ev["feedback"], "tasks": ev["tasks"]},
                )
                db.add(child, iteration=it, parent_id=parent.id)
                admitted = child.id in db.active_programs

            rec = {
                "phase": "evolve",
                "iteration": it,
                "island": db.current_island,
                "mode": mode,
                "intensity": round(intensity, 3),
                "paradigm_used": paradigm["idea"] if paradigm else None,
                "parent_id": parent.id,
                "family_id": child_family,
                "control_loop": child_loop,
                "validity": ev["validity"],
                "safety_violation": ev["safety_violation"],
                "admitted": admitted,
                "combined_score": ev["combined_score"],
                "task_completion_rate": ev["task_completion_rate"],
                "recovery_success_rate": ev["recovery_success_rate"],
                "false_positive_rate": ev["false_positive_rate"],
                "median_latency_ms": ev["median_latency_ms"],
                "llm_gen_ms": round(llm_ms, 1),
                "error": ev.get("error"),
            }
            records.append(rec)
            with stats_path.open("a", encoding="utf-8") as sf:
                sf.write(json.dumps(rec) + "\n")
            print(
                f"  [iter {it}/{num_iters}] island={db.current_island} mode={mode} I={intensity:.2f} "
                f"valid={ev['validity']} fam={child_family} loop={child_loop} "
                f"score={ev['combined_score']:.3f} llm={llm_ms/1000:.1f}s admitted={admitted}",
                flush=True,
            )
            db.end_iteration(it)

        # Summarize Pareto front & pilot report
        pareto_front = db.get_global_pareto_front()
        pareto_summary = [
            {
                "id": p.id,
                "family_id": (p.metadata or {}).get("family_id"),
                "metrics": p.metrics,
            }
            for p in pareto_front
        ]
        report = {
            "timestamp": datetime.now().isoformat(),
            "skydiscover_commit": "3fa5da1",
            "baseline_commit": "c91227c",
            "worker_model": "qwen3.5-4b.gguf (CPU-only, :8090)",
            "seed_count": len(seeds),
            "evolve_iterations": num_iters,
            "unsafe_probe_rejected": unsafe_rejected,
            "valid_generated": sum(1 for r in records if r.get("phase") == "evolve" and r.get("validity") == 1),
            "rejected_generated": sum(1 for r in records if r.get("phase") == "evolve" and r.get("validity") == 0),
            "distinct_families_seen": sorted(distinct_families),
            "num_islands_final": db.num_islands,
            "paradigm_injections": paradigm_idx,
            "pareto_front": pareto_summary,
            "stats_jsonl": str(stats_path),
            "records": records,
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n[pilot] Report written to {report_path}", flush=True)
        print(f"[pilot] Valid generated: {report['valid_generated']}/{num_iters} | Unsafe probe rejected: {unsafe_rejected} | Pareto front size: {len(pareto_summary)}", flush=True)
        return 0
    finally:
        if started_qwen:
            stop_qwen_server()


if __name__ == "__main__":
    raise SystemExit(main())
