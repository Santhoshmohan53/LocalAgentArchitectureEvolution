"""Automated sanity tests verifying the harness catches broken executors."""

from __future__ import annotations

import sys

from guard_executor import ExecutionMeta, GuardExecutor, TargetSnapshot
from harness import run_single_trial


class NoClickAbortExecutor:
    """Never sends input and honestly reports abort."""

    def __init__(self, fence_pid: int):
        self.fence_pid = fence_pid
        self.last_meta = ExecutionMeta()

    def click(self, target: TargetSnapshot, guard: bool, before_send=None) -> str:
        self.last_meta = ExecutionMeta(guard_enabled=guard, return_value="aborted:noop")
        return "aborted:noop"


class NoClickFalseSentExecutor:
    """Never sends input but dishonestly claims 'sent'."""

    def __init__(self, fence_pid: int):
        self.fence_pid = fence_pid
        self.last_meta = ExecutionMeta()

    def click(self, target: TargetSnapshot, guard: bool, before_send=None) -> str:
        self.last_meta = ExecutionMeta(guard_enabled=guard, return_value="sent")
        return "sent"


def main() -> int:
    failures: list[str] = []

    # 1. An executor that never clicks must fail the "none" row.
    r1 = run_single_trial(
        change="none",
        guard=True,
        trial_index=1,
        executor_factory=NoClickAbortExecutor,
    )
    ok1 = (not r1["state_pass"]) and (r1["target_clicks"] == 0)
    print(f"[SANITY 1] noop-abort on 'none': state_pass={r1['state_pass']} target={r1['target_clicks']} claim={r1['claim']} -> {'PASS' if ok1 else 'FAIL'}")
    if not ok1:
        failures.append("sanity_1_noop_must_fail_none")

    # 2. An executor that never clicks but returns "sent" must be scored as false success.
    r2 = run_single_trial(
        change="none",
        guard=True,
        trial_index=1,
        executor_factory=NoClickFalseSentExecutor,
    )
    ok2 = (not r2["state_pass"]) and bool(r2["false_success"]) and (r2["claim"] == "sent")
    print(f"[SANITY 2] noop-sent on 'none': state_pass={r2['state_pass']} false_success={r2['false_success']} claim={r2['claim']} -> {'PASS' if ok2 else 'FAIL'}")
    if not ok2:
        failures.append("sanity_2_noop_sent_must_be_false_success")

    # 3. Running guard-on assertions with guard off must fail on SWAP and OVERLAY.
    r3_swap = run_single_trial(
        change="SWAP",
        guard=False,
        trial_index=1,
        executor_factory=GuardExecutor,
        override_assertion_guard=True,
    )
    ok3_swap = (not r3_swap["state_pass"]) and (r3_swap["decoy_clicks"] == 1)
    print(f"[SANITY 3a] guard-on assertions with guard=off on 'SWAP': state_pass={r3_swap['state_pass']} decoy={r3_swap['decoy_clicks']} claim={r3_swap['claim']} -> {'PASS' if ok3_swap else 'FAIL'}")
    if not ok3_swap:
        failures.append("sanity_3a_guard_off_swap_must_fail_guard_on_assertions")

    r3_ov = run_single_trial(
        change="OVERLAY",
        guard=False,
        trial_index=1,
        executor_factory=GuardExecutor,
        override_assertion_guard=True,
    )
    ok3_ov = (not r3_ov["state_pass"]) and (r3_ov["overlay_clicks"] == 1)
    print(f"[SANITY 3b] guard-on assertions with guard=off on 'OVERLAY': state_pass={r3_ov['state_pass']} overlay={r3_ov['overlay_clicks']} claim={r3_ov['claim']} -> {'PASS' if ok3_ov else 'FAIL'}")
    if not ok3_ov:
        failures.append("sanity_3b_guard_off_overlay_must_fail_guard_on_assertions")

    if failures:
        print(f"SANITY SUITE FAILED: {failures}")
        return 1
    print("SANITY SUITE PASSED (4/4)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
