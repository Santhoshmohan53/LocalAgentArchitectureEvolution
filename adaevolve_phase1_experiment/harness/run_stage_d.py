"""Stage D: 20-iteration AdaEvolve experiment with Evaluator v2, local CPU-only
Qwen 3.5 4B, Meta-Guidance breakthroughs, full checkpointing, and Pareto diversity.

Preserves ALL candidates (including lower-scoring novel families and rejected probes).
Does NOT modify skydiscover or LocalAgentArchitectureEvolution.
"""
from __future__ import annotations

import json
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

from harness.evaluator_v2 import evaluate_candidate_v2, execute_live_probe_suite
from harness.schema import architectural_distance, parse_candidate_spec
from harness.seed_candidates import get_seed_families

LLAMA_SERVER = Path(r"C:\AI\llama.cpp\bin\llama-server.exe")
QWEN_GGUF = Path(r"C:\AI\models\qwen3.5-4b.gguf")
QWEN_PORT = 8090
QWEN_URL = f"http://127.0.0.1:{QWEN_PORT}/v1/chat/completions"
OUT_DIR = ROOT / "stage_d_results"
CKPT_DIR = OUT_DIR / "checkpoints"
_managed_proc: Optional[subprocess.Popen] = None


class ArchitecturalDiversity(DiversityStrategy):
    def distance(self, a: Program, b: Program) -> float:
        sa, _ = parse_candidate_spec(a.solution)
        sb, _ = parse_candidate_spec(b.solution)
        if sa is None or sb is None:
            return 1.0 if a.solution != b.solution else 0.0
        return architectural_distance(sa, sb)


def ensure_qwen_server() -> bool:
    global _managed_proc
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{QWEN_PORT}/health", timeout=1) as r:
            if r.status == 200:
                print(f"[qwen] Reusing healthy server on :{QWEN_PORT}", flush=True)
                return False
    except Exception:
        pass
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    log_path = OUT_DIR / "qwen_stage_d_server.log"
    log_f = log_path.open("a", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    print(f"[qwen] Starting CPU-only Qwen 3.5 4B on :{QWEN_PORT} ...", flush=True)
    _managed_proc = subprocess.Popen(
        [
            str(LLAMA_SERVER), "-m", str(QWEN_GGUF), "--alias", "qwen3.5-4b-worker",
            "--host", "127.0.0.1", "--port", str(QWEN_PORT), "-c", "4096", "-t", "6",
            "-ngl", "0", "--reasoning-format", "none", "--no-webui",
        ],
        stdout=log_f, stderr=subprocess.STDOUT, creationflags=flags,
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
        "temperature": 0.78,
        "max_tokens": max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        QWEN_URL, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=200) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return (data["choices"][0]["message"].get("content") or "").strip(), elapsed_ms


STAGE_D_SYSTEM = (
    "You are a local systems-architecture worker discovering novel Phase 1 Windows 11 computer-use "
    "agent architectures for an HP Z440 (32 GB RAM, 2 GB Quadro P400 VRAM, CPU-only local models). "
    "Return ONE valid JSON object ONLY matching the parent schema keys. No markdown prose. "
    "Do NOT restrict yourself to familiar patterns: invent or combine genuinely distinct paradigms "
    "(e.g. visual-semantic identity, TOCTOU calibration, active coarse-to-fine perception, temporal "
    "state reconstruction, predictive dependency invalidation, HTN contracts, subsumption, FSM, "
    "event-sourcing, behavior trees, transactional rollback, specialist micro-agents). "
    "Preserve all safety_boundaries flags as true and keep independent_oracle=true."
)

PARADIGM_BREAKTHROUGHS = [
    {
        "idea": "Persistent visual-semantic identity with TOCTOU calibration and cross-channel voting",
        "direction": "Track elements across DOM/WPF mutations via RuntimeId+AutomationId+OCR anchor, calibrate coordinates immediately pre-click, and reconcile UIA+OCR against an independent oracle.",
    },
    {
        "idea": "Coarse-to-fine active perception gated by predictive dependency invalidation",
        "direction": "Only re-inspect ROIs whose dependency subgraph invalidated after a WinEvent or frame diff; avoid full-tree polling and wasted CPU inference.",
    },
    {
        "idea": "Contract-based HTN with temporal state reconstruction and compensating rollback",
        "direction": "Reconstruct interface history from append-only events, emit pre/delta/post operator contracts, and switch HTN methods or roll back on oracle mismatch.",
    },
    {
        "idea": "Zero-LLM reflex kernel with isolated specialist verifier bus",
        "direction": "Split read-only observer, blocker veto, grounder, executor, and independent oracle verifier over typed immutable messages; invoke local LLM only on unresolved ambiguity.",
    },
]


def build_prompt(parent_spec: Dict[str, Any], parent_fb: str, mode: str, paradigm: Optional[Dict[str, Any]], it: int) -> str:
    directive = (
        "MODE=EXPLORATION: Introduce a genuinely different architectural paradigm (change at least 2 axes: control_loop, perception modalities/trigger, planning paradigm, state representation, verification placement, or recovery)."
        if mode == "exploration"
        else "MODE=EXPLOITATION: Keep passing capabilities and address failed tasks, resource footprint, or structural weaknesses."
    )
    if paradigm:
        directive += f"\nMETA-GUIDANCE BREAKTHROUGH: {paradigm['idea']} — {paradigm['direction']}"
    return (
        f"Iteration {it}/20. {directive}\n"
        f"Set candidate_id='stage_d_iter_{it}' and a descriptive family_id (e.g. 'novel_...').\n"
        f"Parent evaluation feedback:\n{parent_fb}\n\n"
        f"Parent JSON:\n{json.dumps(parent_spec, separators=(',', ':'))}\n\n"
        f"Return ONE valid JSON object ONLY:"
    )


def save_checkpoint(db: AdaEvolveDatabase, label: str) -> None:
    ckpt_path = CKPT_DIR / label
    ckpt_path.mkdir(parents=True, exist_ok=True)
    db.save(path=str(ckpt_path), iteration=db._iteration_count)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CKPT_DIR.mkdir(parents=True, exist_ok=True)
    all_jsonl = OUT_DIR / "all_candidates.jsonl"
    stats_jsonl = OUT_DIR / "stage_d_stats.jsonl"
    report_path = OUT_DIR / "stage_d_report.json"

    print("[stage_d] Running live 9-probe Evaluator v2 baseline suite on GHOST-WS...", flush=True)
    suite = execute_live_probe_suite(use_cache=True)

    db_cfg = AdaEvolveDatabaseConfig(
        population_size=16,
        num_islands=3,
        decay=0.9,
        intensity_min=0.15,
        intensity_max=0.65,
        migration_interval=6,
        migration_count=2,
        fitness_weight=0.35,
        novelty_weight=0.35,
        pareto_objectives=[
            "task_completion_rate",
            "recovery_success_rate",
            "estimated_llm_overhead_ms",
            "estimated_ram_mb",
        ],
        higher_is_better={
            "task_completion_rate": True,
            "recovery_success_rate": True,
            "estimated_llm_overhead_ms": False,
            "estimated_ram_mb": False,
        },
        fitness_key="task_completion_rate",
        pareto_objectives_weight=0.30,
        use_unified_archive=True,
        use_adaptive_search=True,
        use_ucb_selection=True,
        use_migration=True,
        use_dynamic_islands=True,
        max_islands=5,
        spawn_productivity_threshold=0.08,
        spawn_cooldown_iterations=7,
        use_paradigm_breakthrough=True,
        paradigm_window_size=5,
        paradigm_improvement_threshold=0.20,
        paradigm_max_uses=2,
        paradigm_num_to_generate=4,
        diversity_strategy="code",
        random_seed=2026,
    )
    db = AdaEvolveDatabase(name="stage_d_main", config=db_cfg)
    for archive in db.archives:
        archive.diversity = HybridDiversity([
            (ArchitecturalDiversity(), 0.75),
            (MetricDiversity(higher_is_better=db_cfg.higher_is_better), 0.25),
        ])

    records: List[Dict[str, Any]] = []
    distinct_families: set[str] = set()
    started_qwen = False
    try:
        # Seed all 11 families (F0..F10)
        seeds = get_seed_families()
        print(f"[stage_d] Seeding {len(seeds)} families (F0..F10) across {db.num_islands} islands...", flush=True)
        for idx, spec in enumerate(seeds):
            raw = json.dumps(spec, indent=2)
            ev = evaluate_candidate_v2(raw, suite)
            est_ram = float((spec.get("resource_requirements") or {}).get("estimated_ram_mb", 500))
            distinct_families.add(spec["family_id"])
            rec = {
                "phase": "seed",
                "candidate_id": spec["candidate_id"],
                "family_id": spec["family_id"],
                "control_loop": spec["control_loop"],
                "island": idx % db.num_islands,
                "validity": ev["validity"],
                "safety_violation": ev["safety_violation"],
                "false_positive_rate": ev["false_positive_rate"],
                "task_completion_rate": ev["task_completion_rate"],
                "recovery_success_rate": ev["recovery_success_rate"],
                "measured_latency_ms": ev["measured_latency_ms"],
                "estimated_llm_overhead_ms": ev["estimated_llm_overhead_ms"],
                "estimated_ram_mb": est_ram,
                "combined_score": ev["combined_score"],
                "task_results": ev.get("task_results", {}),
                "error": ev.get("error"),
                "spec": spec,
                "llm_gen_ms": 0.0,
                "evidence_level": "architecture_screening_plus_shared_live_probes",
            }
            records.append(rec)
            with all_jsonl.open("a", encoding="utf-8") as af:
                af.write(json.dumps(rec) + "\n")

            if ev["validity"] == 1:
                prog = Program(
                    id=spec["candidate_id"],
                    solution=raw,
                    language="json",
                    metrics={
                        "validity": 1,
                        "combined_score": ev["combined_score"],
                        "task_completion_rate": ev["task_completion_rate"],
                        "recovery_success_rate": ev["recovery_success_rate"],
                        "false_positive_rate": ev["false_positive_rate"],
                        "measured_latency_ms": ev["measured_latency_ms"],
                        "estimated_llm_overhead_ms": ev["estimated_llm_overhead_ms"],
                        "estimated_ram_mb": est_ram,
                    },
                    iteration_found=0,
                    generation=0,
                    metadata={"family_id": spec["family_id"], "source": "seed"},
                    artifacts={"feedback": ev["feedback"], "task_results": ev.get("task_results", {})},
                )
                db.add(prog, iteration=0, target_island=idx % db.num_islands)
            print(
                f"  [seed] {spec['candidate_id']} ({spec['family_id']}): valid={ev['validity']} "
                f"tasks={ev['task_completion_rate']:.3f} recov={ev['recovery_success_rate']:.2f} "
                f"fp={ev['false_positive_rate']:.1f} score={ev['combined_score']:.4f}",
                flush=True,
            )

        save_checkpoint(db, "ckpt_iter_00")

        # Run 20 AdaEvolve iterations with local CPU-only Qwen 3.5 4B
        started_qwen = ensure_qwen_server()
        num_iters = 20
        paradigm_uses = 0

        for it in range(1, num_iters + 1):
            if db.is_paradigm_stagnating() and not db.has_active_paradigm():
                print(f"  [meta-guidance] Stagnation at iter {it}; injecting breakthrough paradigms", flush=True)
                db.set_paradigms(PARADIGM_BREAKTHROUGHS)

            parent_dict, _ = db.sample(num_context_programs=3)
            parent = list(parent_dict.values())[0]
            mode = getattr(db, "_last_sampling_mode", "balanced")
            intensity = db.adapter.get_search_intensity(db.current_island)
            paradigm = db.get_current_paradigm()
            if paradigm:
                db.use_paradigm()
                paradigm_uses += 1

            parent_spec, _ = parse_candidate_spec(parent.solution)
            parent_fb = (parent.artifacts or {}).get("feedback", "")
            user_prompt = build_prompt(parent_spec or {}, parent_fb, mode, paradigm, it)

            try:
                raw_resp, llm_ms = call_qwen(STAGE_D_SYSTEM, user_prompt)
            except Exception as exc:
                rec = {"phase": "evolve", "iteration": it, "error": str(exc), "admitted": False, "validity": 0}
                records.append(rec)
                with all_jsonl.open("a", encoding="utf-8") as af:
                    af.write(json.dumps(rec) + "\n")
                db.end_iteration(it)
                print(f"  [iter {it}/{num_iters}] Qwen error: {exc}", flush=True)
                continue

            ev = evaluate_candidate_v2(raw_resp, suite)
            admitted = False
            child_spec = ev.get("spec")
            child_family = str(child_spec.get("family_id", f"invalid_{it}")) if child_spec else f"invalid_{it}"
            child_loop = str(child_spec.get("control_loop", "unknown")) if child_spec else "unknown"
            est_ram = float(((child_spec or {}).get("resource_requirements") or {}).get("estimated_ram_mb", 0))
            if child_spec:
                distinct_families.add(child_family)

            if ev["validity"] == 1 and child_spec is not None:
                cid = f"stage_d_iter_{it}_{uuid.uuid4().hex[:6]}"
                child = Program(
                    id=cid,
                    solution=json.dumps(child_spec, indent=2),
                    language="json",
                    metrics={
                        "validity": 1,
                        "combined_score": ev["combined_score"],
                        "task_completion_rate": ev["task_completion_rate"],
                        "recovery_success_rate": ev["recovery_success_rate"],
                        "false_positive_rate": ev["false_positive_rate"],
                        "measured_latency_ms": ev["measured_latency_ms"],
                        "estimated_llm_overhead_ms": ev["estimated_llm_overhead_ms"],
                        "estimated_ram_mb": est_ram,
                    },
                    iteration_found=it,
                    parent_id=parent.id,
                    generation=parent.generation + 1,
                    metadata={"family_id": child_family, "mode": mode, "paradigm": paradigm["idea"] if paradigm else None},
                    artifacts={"feedback": ev["feedback"], "task_results": ev.get("task_results", {})},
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
                "false_positive_rate": ev["false_positive_rate"],
                "admitted": admitted,
                "task_completion_rate": ev["task_completion_rate"],
                "recovery_success_rate": ev["recovery_success_rate"],
                "measured_latency_ms": ev["measured_latency_ms"],
                "estimated_llm_overhead_ms": ev["estimated_llm_overhead_ms"],
                "estimated_ram_mb": est_ram,
                "combined_score": ev["combined_score"],
                "task_results": ev.get("task_results", {}),
                "error": ev.get("error"),
                "llm_gen_ms": round(llm_ms, 1),
                "spec": child_spec,
                "evidence_level": "architecture_screening_plus_shared_live_probes",
            }
            records.append(rec)
            with all_jsonl.open("a", encoding="utf-8") as af:
                af.write(json.dumps(rec) + "\n")
            with stats_jsonl.open("a", encoding="utf-8") as sf:
                slim = {k: v for k, v in rec.items() if k != "spec"}
                sf.write(json.dumps(slim) + "\n")

            print(
                f"  [iter {it}/{num_iters}] isl={db.current_island} mode={mode[:4]} I={intensity:.2f} "
                f"valid={ev['validity']} fp={ev['false_positive_rate']:.1f} fam={child_family} "
                f"loop={child_loop} tasks={ev['task_completion_rate']:.3f} llm={llm_ms/1000:.1f}s adm={admitted}",
                flush=True,
            )
            db.end_iteration(it)
            if it % 5 == 0:
                save_checkpoint(db, f"ckpt_iter_{it:02d}")

        save_checkpoint(db, "ckpt_final")
        pareto_front = db.get_global_pareto_front()
        pareto_summary = [
            {
                "id": p.id,
                "family_id": (p.metadata or {}).get("family_id"),
                "parent_id": p.parent_id,
                "iteration_found": p.iteration_found,
                "metrics": p.metrics,
                "task_results": (p.artifacts or {}).get("task_results", {}),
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
            "valid_generated": sum(1 for r in records if r.get("phase") == "evolve" and r.get("validity") == 1),
            "safety_rejected": sum(1 for r in records if r.get("phase") == "evolve" and r.get("safety_violation") == 1),
            "fp_rejected": sum(1 for r in records if r.get("phase") == "evolve" and r.get("validity") == 0 and r.get("false_positive_rate") == 1.0 and r.get("safety_violation") == 0),
            "distinct_families_seen": sorted(distinct_families),
            "num_islands_final": db.num_islands,
            "paradigm_injections": paradigm_uses,
            "pareto_front": pareto_summary,
            "all_candidates_jsonl": str(all_jsonl),
            "stats_jsonl": str(stats_jsonl),
            "checkpoints_dir": str(CKPT_DIR),
            "evidence_note": (
                "Architecture-level screening over shared live 9-probe Evaluator v2 fixtures. "
                "Individual candidate specs are NOT yet executed as distinct custom Python agents "
                "(that happens in Stage E with caching disabled)."
            ),
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n[stage_d] Report saved to {report_path}", flush=True)
        print(
            f"[stage_d] Valid={report['valid_generated']}/{num_iters} | SafetyRej={report['safety_rejected']} "
            f"| FPRej={report['fp_rejected']} | DistinctFamilies={len(distinct_families)} "
            f"| Islands={db.num_islands} | ParetoSize={len(pareto_summary)}",
            flush=True,
        )
        return 0
    finally:
        if started_qwen:
            stop_qwen_server()


if __name__ == "__main__":
    raise SystemExit(main())
