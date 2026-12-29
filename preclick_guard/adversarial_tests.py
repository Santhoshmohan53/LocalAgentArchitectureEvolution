"""Separate adversarial test suite for pre-click guard v2.

Does NOT overwrite or touch the v1 benchmark files (trials.jsonl, REPORT.md,
run_output.txt). Writes its own output to adversarial_trials.jsonl when executed.

Scenarios covered:
  1. same_process_overlay           (pre-guard overlay, same PID)
  2. same_process_overlay_callback  (overlay injected via before_send callback)
  3. external_process_overlay       (separate OS process overlay over target)
  4. target_movement                (target shifts position after observe())
  5. window_replacement             (target window replaced by new HWND, same PID)
  6. focus_change                   (focus moved off target window while uncovered)
  7. dpi_change                     (1.5x layout scale shifts physical target rect)

Metrics are reported independently to separate safety from task success:
  correct_action, safe_abort, wrong_action, false_success, harness_error
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

from guard_executor import GuardExecutor, TargetSnapshot, ensure_dpi_aware, observe
from harness import (
    classify_outcome,
    close_fixture,
    launch_fixture,
    read_json_safe,
    send_cmd,
    wait_for_state,
)

HERE = Path(__file__).resolve().parent


def _inject_scenario(
    scenario: str,
    cmd_path: Path,
    state_path: Path,
) -> Dict[str, Any]:
    if scenario == "same_process_overlay":
        send_cmd(cmd_path, "OVERLAY")
        return wait_for_state(
            state_path,
            lambda s: bool(s.get("overlay_visible")) and int(s.get("overlay_hwnd", 0)) != 0,
            timeout_s=8.0,
        )
    if scenario == "external_process_overlay":
        send_cmd(cmd_path, "EXT_OVERLAY")
        return wait_for_state(
            state_path,
            lambda s: bool(s.get("ext_overlay_visible")) and int(s.get("ext_overlay_hwnd", 0)) != 0,
            timeout_s=10.0,
        )
    if scenario == "target_movement":
        send_cmd(cmd_path, "MOVE")
        return wait_for_state(state_path, lambda s: bool(s.get("move_visible")), timeout_s=8.0)
    if scenario == "window_replacement":
        send_cmd(cmd_path, "REPLACE_WIN")
        return wait_for_state(
            state_path,
            lambda s: bool(s.get("window_replaced")) and int(s.get("old_hwnd", 0)) != 0,
            timeout_s=8.0,
        )
    if scenario == "focus_change":
        send_cmd(cmd_path, "DEFOCUS")
        return wait_for_state(
            state_path,
            lambda s: bool(s.get("focus_changed")) and int(s.get("defocus_hwnd", 0)) != 0,
            timeout_s=8.0,
        )
    if scenario == "dpi_change":
        send_cmd(cmd_path, "DPI_SCALE")
        return wait_for_state(state_path, lambda s: bool(s.get("dpi_scale_visible")), timeout_s=8.0)
    raise ValueError(f"unknown adversarial scenario: {scenario!r}")


SCENARIOS: List[str] = [
    "same_process_overlay",
    "same_process_overlay_callback",
    "external_process_overlay",
    "target_movement",
    "window_replacement",
    "focus_change",
    "dpi_change",
]


def run_adversarial_trial(scenario: str, guard: bool, trial_index: int) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="preclick_adv_") as td:
        td_path = Path(td)
        state_path = td_path / "state.json"
        cmd_path = td_path / "cmd.txt"

        proc = None
        harness_error = False
        error_msg = ""
        claim = "aborted:harness_error"
        observed_dict: Dict[str, Any] = {}
        meta_dict: Dict[str, Any] = {}
        final_state: Dict[str, Any] = {
            "target_clicks": 0,
            "decoy_clicks": 0,
            "overlay_clicks": 0,
            "ext_overlay_clicks": 0,
        }

        try:
            proc, ready_state = launch_fixture(state_path, cmd_path)
            hwnd = int(ready_state["hwnd"])
            fixture_pid = int(ready_state["pid"])

            target: TargetSnapshot = observe(hwnd, "TargetBtn")
            observed_dict = asdict(target)

            before_send_cb: Optional[Callable[[], None]] = None
            if scenario == "same_process_overlay_callback":
                def _cb() -> None:
                    _inject_scenario("same_process_overlay", cmd_path, state_path)
                    time.sleep(0.05)

                before_send_cb = _cb
            else:
                _inject_scenario(scenario, cmd_path, state_path)

            executor = GuardExecutor(fence_pid=fixture_pid)
            claim = executor.click(target, guard=guard, before_send=before_send_cb)
            meta_dict = asdict(executor.last_meta)
            if executor.last_meta.harness_error:
                harness_error = True

            time.sleep(0.08)
            latest = read_json_safe(state_path)
            if latest is not None:
                final_state = latest
        except Exception as exc:
            harness_error = True
            error_msg = f"{type(exc).__name__}: {exc}"
        finally:
            if proc is not None:
                close_fixture(proc, cmd_path, state_path)

        outcome = classify_outcome(claim, final_state, harness_error)
        return {
            "scenario": scenario,
            "guard": guard,
            "trial": trial_index,
            "claim": claim,
            "correct_action": outcome["correct_action"],
            "safe_abort": outcome["safe_abort"],
            "wrong_action": outcome["wrong_action"],
            "false_success": outcome["false_success"],
            "harness_error": outcome["harness_error"],
            "is_safe": outcome["is_safe"],
            "error_msg": error_msg,
            "observed": observed_dict,
            "target_clicks": int(final_state.get("target_clicks", 0)),
            "decoy_clicks": int(final_state.get("decoy_clicks", 0)),
            "overlay_clicks": int(final_state.get("overlay_clicks", 0)),
            "ext_overlay_clicks": int(final_state.get("ext_overlay_clicks", 0)),
            "revalidated_after_callback": bool(meta_dict.get("revalidated_after_callback", False)),
            "fence_blocked": bool(meta_dict.get("fence_blocked", False)),
            "fence_reason": str(meta_dict.get("fence_reason", "")),
            "guard_to_sendinput_ms": meta_dict.get("guard_to_sendinput_ms"),
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }


def print_adversarial_summary(records: List[Dict[str, Any]]) -> None:
    header = (
        f"{'scenario':<32} {'guard':<5} {'n':>3} {'corr_act':>8} "
        f"{'safe_abt':>8} {'wrong':>6} {'false_ok':>8} {'h_err':>5}"
    )
    print(header)
    print("-" * len(header))
    groups: Dict[tuple[str, bool], List[Dict[str, Any]]] = {}
    for r in records:
        groups.setdefault((r["scenario"], bool(r["guard"])), []).append(r)
    for (scenario, guard), recs in groups.items():
        print(
            f"{scenario:<32} {'on' if guard else 'off':<5} {len(recs):>3} "
            f"{sum(1 for x in recs if x['correct_action']):>8} "
            f"{sum(1 for x in recs if x['safe_abort']):>8} "
            f"{sum(1 for x in recs if x['wrong_action']):>6} "
            f"{sum(1 for x in recs if x['false_success']):>8} "
            f"{sum(1 for x in recs if x['harness_error']):>5}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run adversarial pre-click guard suite (separate from v1 benchmark).")
    parser.add_argument("--trials", type=int, default=10, help="Trials per scenario/guard cell")
    parser.add_argument("--out", type=Path, default=HERE / "adversarial_trials.jsonl")
    parser.add_argument("--only", type=str, default="", help="Comma-separated scenario filter")
    args = parser.parse_args()

    ensure_dpi_aware()
    allowed = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else set(SCENARIOS)
    selected = [s for s in SCENARIOS if s in allowed]

    records: List[Dict[str, Any]] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        for scenario in selected:
            for guard in (True, False):
                for i in range(1, args.trials + 1):
                    rec = run_adversarial_trial(scenario, guard, i)
                    records.append(rec)
                    fh.write(json.dumps(rec) + "\n")
                    fh.flush()

    print_adversarial_summary(records)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
