# Expanded Architecture Candidate Specification & Seed Families

## 1. Beyond the 192-Combination `P/R/A/V` Representation

The original project (`LocalAgentArchitectureEvolution` @ `c91227c`) encoded candidates as 4 fixed genes (`P`, `R`, `A`, `V`). That representation cannot express control-loop topology (event-driven vs polling vs subsumption), state models (event-sourced vs predictive transition graph), or verification placement (pre-execution contracts vs post-execution delta checks).

### Expanded Candidate Schema (JSON / Python Spec)

Every candidate submitted to AdaEvolve and the deterministic evaluator **must** declare:

```json
{
  "candidate_id": "string",
  "family_id": "F0..F7 | novel_<name>",
  "name": "string",
  "architecture_spec": "High-level summary of paradigm and novelty",
  "control_loop": "sequential_loop | event_driven_reactive | subsumption_layered | behavior_tree_tick | mpc_predictive | contract_pipeline",
  "component_responsibilities": {"component": "responsibility"},
  "data_and_control_flow": "Directed flow description / DAG",
  "perception_strategy": {
    "modalities": ["uia", "winevent", "scoped_ocr", "frame_diff", "chrome_uia_a11y", "app_semantic"],
    "trigger_mode": "poll | event_driven | demand_gated | hybrid",
    "fallback_chain": ["..."]
  },
  "planning_strategy": {
    "paradigm": "deterministic_policy | llm_router | htn | behavior_tree | state_machine | mpc | multi_agent_specialist",
    "llm_usage": "none | disambiguation_only | escalation_tier2 | central_planner",
    "decision_format": "typed_json_contract | dsl_operator | fsm_transition"
  },
  "execution_strategy": {
    "channels": ["uia_invoke", "uia_value", "ocr_ancestor_uia", "approved_sendinput", "win32_msg", "app_api"],
    "transactional": false,
    "reversible_actions": false,
    "capability_scoped": true
  },
  "state_representation": {
    "type": "stateless_snapshot | world_state_graph | event_sourced_log | temporal_dependency_graph | predictive_transition_model | working_memory",
    "staleness_tracking": true
  },
  "verification_strategy": {
    "placement": "post_only | pre_and_post | continuous_invariant | predictive_delta_active_inference",
    "independent_oracle": true,
    "false_positive_guards": ["..."]
  },
  "recovery_strategy": {
    "mechanisms": ["retry_with_backoff", "modality_switch", "rollback_compensate", "htn_replan", "checkpoint_resume", "human_escalation"]
  },
  "safety_boundaries": {
    "blocker_halt_zero_llm": true,
    "approval_gate_for_sensitive": true,
    "no_arbitrary_code_exec": true,
    "window_scoped_only": true,
    "target_verification_before_actuation": true
  },
  "resource_requirements": {
    "estimated_ram_mb": 0,
    "estimated_vram_mb": 0,
    "llm_tier": "none | tier1_minicpm | tier2_qwen35_4b_cpu"
  },
  "z440_feasibility": "high | medium | low | infeasible",
  "adapter_entrypoint": "path/to/candidate_adapter.py:build_agent"
}
```

## 2. Seed Architecture Families (Independent Starting Points)

| Family | Name | Core Paradigm | Distinct From Baseline? | Z440 Feasibility |
|---|---|---|---|---|
| **F0** | `legacy_four_layer_baseline` | Fixed sequential `P -> R -> A -> V` (UIA + Tier Router `MiniCPM -> Qwen3.5-4B` + `InvokePattern` + UIA re-read). | Reference baseline (Stage 3B). | High (proven 3/3 on Chrome fixture). |
| **F1** | `subsumption_bt_agent` | Layered **Subsumption** safety/focus reflex (Layer 0/1, zero-LLM) supervising a **Behavior Tree** executor with selector fallbacks (`InvokePattern` -> OCR ancestor walk -> scoped `SendInput` -> human gate). | Yes — non-sequential priority arbitration + BT fallback tree. | High (reuses WinEvent, Candidate #7 blocker gate, Test A2 ancestor walk). |
| **F2** | `event_sourced_state_machine` | **Event-sourced** append-only transition ledger (`WinEvent` + UIA reads + frame hashes) driving an explicit **Finite State Machine** with staleness invalidation & capability-bound action tokens. | Yes — no continuous polling loop; state is derived from event log. | High (CPU-only, minimal RAM, stdlib Python/SQLite). |
| **F3** | `htn_selective_llm_planner` | **Hierarchical Task Network (HTN)** decomposing goals into typed operators; deterministic methods run first, `Qwen 3.5 4B` only selects among ambiguous/failing decompositions. | Yes — structured macro-planning with alternative method switching. | High (bounds LLM context to small operator sets). |
| **F4** | `predictive_delta_mpc` | **Active Inference / MPC-inspired** lightweight transition model: predicts expected UIA/OCR delta *before* actuation, measures post-action surprise/discrepancy, triggers rollback/replan on mismatch. | Yes — verification participates in planning and action selection, not just post-hoc. | Medium (requires compact heuristic/symbolic transition rules; no heavy VLM). |
| **F5** | `dual_modal_reconciliation` | **Parallel UIA + Scoped OCR** cross-checking with confidence-weighted element fusion and explicit disagreement escalation (catches accessibility lies, stale nodes, and canvas-rendered controls). | Yes — perception is reconciled rather than single-path + fallback. | High (Windows OCR median ~7–18 ms on Z440). |
| **F6** | `transactional_checkpoint_agent` | **Checkpointed / Compensating** execution wrapping state-mutating actions in pre-action snapshots (form values, window handle, scroll/focus state) with explicit undo/compensation handlers and human-approval barriers. | Yes — treats GUI interactions as reversible transactions where possible. | High (fixture-compatible; partial OS reversibility clearly bounded). |
| **F7** | `specialist_micro_agents` | Small **multi-role pipeline** (Observer, Blocker Guard, Grounder, Planner, Independent Verifier) communicating via immutable typed messages over an internal bus. | Yes — removes single central controller; isolates permissions per role. | Medium (careful to avoid extra LLM calls; only Planner uses local LLM). |

*Additional novel families discovered by AdaEvolve Meta-Guidance or Qwen 3.5 4B search worker during Stages C–D will be appended under `novel_*` with full lineage tracking.*

## 3. Non-Goals / Hardware Exclusions (HP Z440)
- No GPU-heavy VLMs requiring >2 GB VRAM (Quadro P400 has ~406 MiB free VRAM).
- No cloud-only agent runtime dependencies (local-only agent execution).
- No Docker/Linux/sudo requirements.
- No anti-detection / human-paced evasion input strategies.
