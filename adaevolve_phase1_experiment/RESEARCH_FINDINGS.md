# Independent Paradigm Discovery & Research Findings

**Role:** Research Director (Antigravity / Gemini) — selective cross-discipline research to reduce LLM training-distribution bias in AdaEvolve candidate generation.

## 1. Challenging Mainstream Computer-Use Assumptions

| Mainstream Assumption | Challenge / Counter-Hypothesis | Candidate Paradigm Shift |
|---|---|---|
| Perception must precede reasoning in a fixed sequential pipeline (`P -> R -> A -> V`). | Fixed loops waste inference on unchanged states and miss transient interrupts. | **Event-driven reactive control** & **Subsumption layers**: OS events (`WinEvent` / UIA events / frame hash gates) wake only the affected layer; safety reflexes pre-empt planning. |
| One central LLM must control the agent. | Small local models (`MiniCPM v4.6`, `Qwen 3.5 4B`) are brittle at both low-level grounding and high-level planning simultaneously. | **Role-split / Specialist hierarchy**: deterministic policy for known contracts, reflex watcher for interrupts, bounded local model for ambiguous disambiguation only. |
| Actions must be generated and executed one-by-one blindly. | Step-by-step LLM loops accumulate compounding errors and drift on slow UIs. | **Compiled sub-plans / Behavior Trees (BT)** with selector fallbacks (`InvokePattern` -> ancestor walk -> scoped `SendInput` -> human gate) and precondition/postcondition guards. |
| The agent is stateless or relies on a sliding screenshot/text window. | Context windows lose causality, misattribute stale elements, and confuse pop-ups with target windows. | **Event-sourced world-state ledger** & **entity/HWND dependency graph** tracking staleness timestamps, focus ownership, and action provenance. |
| Verification occurs only *after* execution. | Post-hoc checks alone cannot stop irreversible or decoy actions before they fire. | **Precondition + Predictive-delta + Independent postcondition gating** (Active Inference / Contract-based design): compare predicted state transition vs actual out-of-band/semantic delta. |
| Error recovery means retrying the same prompt. | Repeating a failing prompt loop triggers identical mistakes and wastes CPU budget. | **Transactional checkpoint / rollback / compensation + method switching**: mark HTN/BT branch failed, restore last safe state when reversible, switch execution modality, or escalate to human approval. |

## 2. Cross-Discipline Sources & Transferable Mechanisms

1. **Robotics — Subsumption Architecture (Brooks) + Behavior Trees (Colledanchise & Ögren)**
   - *Mechanism:* Layered priority arbitration (Layer 0: safety/blocker reflex > Layer 1: window/focus stabilization > Layer 2: task Behavior Tree > Layer 3: LLM replanner).
   - *Why it matters on HP Z440:* Zero-LLM Layer 0/1 prevents unnecessary CPU inference and halts immediately on CAPTCHA/OTP/focus-steal/modal pop-ups (building on Candidate #7's proven zero-LLM blocker gate).
2. **Cognitive Science / Control Theory — Active Inference & Model-Predictive Control (MPC)**
   - *Mechanism:* Maintain a lightweight, explicit predictive transition model `(state, action) -> expected_delta`. Compute surprise/discrepancy between expected and observed UIA/OCR deltas. Trigger replanning or rollback on high discrepancy.
   - *Why it matters:* Directly prevents false-positive success declarations and detects silent UI failures (e.g., WPF `InvokePattern` firing without `EVENT_OBJECT_INVOKED`).
3. **Automated Planning — Hierarchical Task Networks (HTN)**
   - *Mechanism:* Decompose compound goals into ordered methods/operators with explicit preconditions and effects; allow alternative decomposition methods when a branch fails (e.g., `method_uia_invoke` vs `method_ocr_ancestor_walk` vs `method_approved_sendinput`).
   - *Why it matters:* Gives small local models a compact, structured decision space instead of open-ended free-form planning.
4. **Operating Systems & Programming Languages — Event Sourcing & Capability Contracts**
   - *Mechanism:* Append-only event log of UI transitions (`HWND`, `AutomationId`, `hash`, `event_type`, `actor`) paired with capability-scoped action tokens (no action fires without an unexpired, window-bound, target-verified capability).
   - *Why it matters:* Eliminates stale-element clicks, provides deterministic replay/audit logs, and enforces hard safety boundaries *structurally* rather than via prompt instructions.
5. **Adaptive Search Meta-Frameworks — AdaEvolve (`arXiv:2602.20133`) & EvoX (`arXiv:2602.23413`)**
   - *AdaEvolve:* Unified three-level adaptation (local intensity $G$, global UCB island scheduling with dual normalization, paradigm breakthroughs).
   - *EvoX:* Co-evolves solution populations alongside search strategies; useful as a bounded supplementary comparison, though higher meta-LLM call cost on local CPU hardware.

## 3. Implications for Stage B Expanded Search Space

- **Do NOT** constrain AdaEvolve to `LocalAgentArchitectureEvolution`'s 4-gene `P/R/A/V` Cartesian product (192 combinations).
- **DO** seed independent, structurally distinct architecture families (`F0`–`F6`) into AdaEvolve islands so quality-diversity archiving (`UnifiedArchive`) preserves radical alternatives even if their initial implementation scores lower than the mature baseline.
- **DO** override SkyDiscover's stock `ParadigmGenerator` prompt (which prohibits multi-stage pipelines) so Meta-Guidance explores computer-use paradigms grounded in the mechanisms above.
