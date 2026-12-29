# AdaEvolve Implementation Audit (SkyDiscover)

- **Repository:** `https://github.com/skydiscover-ai/skydiscover`
- **Local audit path:** `c:\Users\user\Documents\My Workspace\adaevolve_experiment\repos\skydiscover`
- **Exact commit audited:** `3fa5da1` (`synthesize: add the IDS suite specifications to the key-value store example`)
- **Paper reference:** AdaEvolve (`arXiv:2602.20133`), EvoX (`arXiv:2602.23413`)
- **Evidence basis:** Direct inspection of source files (not README/paper claims only).

## 1. Core Mechanisms (`VERIFIED FACT`)

### Local adaptation — `adaptation.py` (`AdaptiveState`)
- Tracks per-island `accumulated_signal` ($G_t$), `best_score`, `improvement_count`, `total_evaluations`.
- Scale-invariant delta normalization: $\delta = \min(\text{raw\_delta} / (|\text{best\_score}| + \varepsilon), 1.0)$ (first finite improvement normalized to `1.0`).
- Exponential moving average: $G_t = \rho G_{t-1} + (1 - \rho)\delta^2$ with default $\rho = 0.9$.
- Search intensity formula:
  $$I = I_{\min} + \frac{I_{\max} - I_{\min}}{1 + \sqrt{G + \varepsilon}}$$
  High $G$ (productive island) shifts toward exploitation ($I_{\min}$); low $G$ (stagnating island) shifts toward exploration ($I_{\max}$).

### Global island scheduling & resource allocation — `adaptation.py` (`MultiDimensionalAdapter`), `database.py`
- UCB bandit with **decayed magnitude rewards** (`decayed_rewards / decayed_visits + C * sqrt(ln(N) / raw_visits)`), preventing old breakthroughs from starving other islands ("breakthrough memory" fix).
- **Dual normalization:** local best normalizes per-island search intensity; **global best** normalizes cross-island UCB rewards (fixes "Poor Island Bias").
- External migrations call `receive_external_improvement()`, which updates `best_score` and $G$ only — UCB visits and rewards are untouched so islands only earn priority from their own discoveries.
- Ring migration copies top `migration_count` programs every `migration_interval` iterations.
- Dynamic island spawning triggers when `global_productivity < spawn_productivity_threshold` after `spawn_cooldown_iterations`.

### Population management & diversity preservation — `archive/unified_archive.py`, `archive/diversity.py`
- `UnifiedArchive` maintains a flat pool per island with composite elite score:
  - Scalar mode: `(fitness_weight + pareto_weight) * fitness_pct + novelty_weight * novelty_pct`.
  - Multi-objective mode (`pareto_objectives` non-empty): `fitness_weight * fitness_pct + novelty_weight * novelty_pct + pareto_objectives_weight * pareto_pct`.
- k-NN novelty uses pluggable `DiversityStrategy` (`CodeDiversity`, `MetricDiversity`, `HybridDiversity`).
- Eviction uses deterministic crowding: replaces the *most similar non-protected* program.
- Protected set always includes: top `elite_ratio` by elite score, global best fitness on that island, and **all rank-0 Pareto front members** when multi-objective mode is enabled.
- NSGA-II non-dominated sorting and crowding distance are implemented directly inside `UnifiedArchive._compute_pareto_ranking()`.

### Meta-Guidance / Paradigm Breakthrough — `paradigm/tracker.py`, `paradigm/generator.py`
- `ParadigmTracker` keeps a bounded binary global improvement history over `window_size` (default 30; `adaevolve.yaml` uses 10).
- When `improvement_rate < improvement_threshold` and no active paradigm remains, `AdaEvolveController._generate_paradigms_if_needed()` calls `ParadigmGenerator.generate()`.
- When a paradigm is active, `AdaEvolveController._generate_child()` overrides the sampled parent with `best_program` and injects the paradigm guidance into the prompt.
- Uses OpenAI-style `response_format={"type": "json_schema", "strict": True, ...}`.

### Candidate evaluation & checkpointing — `controller.py`, `utils/checkpoint_manager.py`
- Hard-failure rejection before archive admission: candidates with `validity in (0, -1)`, `timeout is True`, or `combined_score == 0` with an error field are dropped from the population and returned as errors.
- Full per-iteration telemetry is written to `adaevolve_iteration_stats_<timestamp>.jsonl`.
- `AdaptiveState`, `MultiDimensionalAdapter`, and `ParadigmTracker` all implement `to_dict()` / `from_dict()` serialization; RNG state is excluded from checkpoints for deterministic seeding.

## 2. Suitability & Required Adaptations for Phase 1 Architecture Discovery

| Capability | Stock SkyDiscover Behavior | Required Harness Adaptation (without modifying `skydiscover` repo) |
|---|---|---|
| **Paradigm Breakthrough Prompt** | `ParadigmGenerator._build_techniques_section()` is hardcoded for numerical optimization (`scipy.optimize.minimize`, `NetworkX`, `scipy.signal`) and says *"Each idea MUST be a single-function library call: Do NOT suggest multi-stage processing"* and *"AVOID: custom research algorithms"*. | **Critical override:** Subclass/replace the paradigm generator inside `adaevolve_experiment/` with computer-use-specific paradigm prompts grounded in our cross-discipline research findings, plus non-strict JSON fallback for local Qwen 3.5 4B. |
| **Hard Safety Gates** | `controller.py` rejects candidates when `validity in (0, -1)` or `error` is present. | Emit `metrics={"validity": 0, "safety_violation": 1, ...}` and `artifacts={"error": reason}` on *any* safety gate failure so unsafe candidates can never enter the archive or be compensated by latency/score. |
| **Multi-Objective / Pareto** | Supported via `pareto_objectives` + `higher_is_better` + `fitness_key` proxy. | Enable explicit Pareto mode over task completion, independent verification, recovery, safety margin/false-positive rate, latency, and peak RAM. |
| **Diversity Metric** | `CodeDiversity` tokenizes Python/JSON text; `MetricDiversity` uses normalized Euclidean metric distance. | Use `HybridDiversity` combining **architectural paradigm tags/control-loop structure** with behavioral metric distance so novel families survive early lower scores. |
| **Local Worker LLM (`Qwen 3.5 4B`)** | Stock config defaults to `gpt-5` with `max_tokens: 32000`. | Configure OpenAI-compatible local `llama-server.exe` (`127.0.0.1:8090`, CPU-only, `-ngl 0`) with bounded `max_tokens`, compact structured JSON specs, and retry/fallback parsing. |

## 3. EvoX Supplementary Comparison Feasibility (`VERIFIED FACT`)

- `skydiscover/optimize/search/evox/controller.py` (`CoEvolutionController`) co-evolves candidate solutions alongside a Python search strategy program (`evox_meta`).
- Requires a separate meta-search LLM config (or `search.share_llm: true`), which **increases LLM call count and wall-clock time** on CPU-only `Qwen 3.5 4B` compared to AdaEvolve for the same number of evaluated candidates.
- **Fairness decision:** Run EvoX only as a bounded supplementary comparison (Condition D) under the same *total candidate evaluation budget* (and explicitly log extra meta-LLM calls/time separately).
