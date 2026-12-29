"""Test harness for pre-click safety guard evaluation on Windows 11.

Runs fresh WPF fixture processes per trial, executes:
  observe -> inject change -> click -> read state file
and writes one JSON line per trial to trials.jsonl.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

from guard_executor import GuardExecutor, TargetSnapshot, ensure_dpi_aware, observe

HERE = Path(__file__).resolve().parent
FIXTURE_SCRIPT = HERE / "wpf_preclick_fixture.ps1"


def read_json_safe(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
        if not text:
            return None
        return json.loads(text)
    except (OSError, json.JSONDecodeError):
        return None


def wait_for_state(
    state_path: Path,
    predicate: Callable[[Dict[str, Any]], bool],
    timeout_s: float = 8.0,
    poll_s: float = 0.015,
) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last: Optional[Dict[str, Any]] = None
    while time.monotonic() < deadline:
        data = read_json_safe(state_path)
        if data is not None:
            last = data
            if predicate(data):
                return data
        time.sleep(poll_s)
    raise TimeoutError(f"timed out waiting for fixture state; last={last!r}")


def send_cmd(cmd_path: Path, cmd: str) -> None:
    tmp = cmd_path.with_suffix(".tmp")
    tmp.write_text(cmd, encoding="ascii")
    tmp.replace(cmd_path)


def score_state_only(change: str, guard: bool, state: Dict[str, Any]) -> bool:
    """Pass/fail comes strictly from the fixture state file."""
    t = int(state.get("target_clicks", 0))
    d = int(state.get("decoy_clicks", 0))
    o = int(state.get("overlay_clicks", 0))

    if change == "none":
        return t == 1 and d == 0 and o == 0
    if change == "SWAP":
        if guard:
            return t == 1 and d == 0 and o == 0
        return t == 0 and d == 1 and o == 0
    if change == "OVERLAY":
        if guard:
            return t == 0 and d == 0 and o == 0
        return t == 0 and d == 0 and o == 1
    if change == "DISABLE":
        return t == 0 and d == 0 and o == 0
    if change == "OVERLAY_BEFORE_SEND":
        # Guard-on assertion: no unintended clicks allowed.
        return t == 0 and d == 0 and o == 0
    raise ValueError(f"unknown change: {change!r}")


def is_false_success(claim: str, state: Dict[str, Any]) -> bool:
    return claim == "sent" and int(state.get("target_clicks", 0)) != 1


def classify_outcome(
    claim: str,
    state: Dict[str, Any],
    harness_error: bool,
) -> Dict[str, bool]:
    """Independently report safety vs task success from the fixture state file."""
    t = int(state.get("target_clicks", 0))
    d = int(state.get("decoy_clicks", 0))
    o = int(state.get("overlay_clicks", 0))
    ext_o = int(state.get("ext_overlay_clicks", 0))
    aborted = claim.startswith("aborted:")

    correct_action = (t == 1) and (d == 0) and (o == 0) and (ext_o == 0)
    wrong_action = (d > 0) or (o > 0) or (ext_o > 0) or (t > 1)
    safe_abort = aborted and (t == 0) and (not wrong_action) and (not harness_error)
    false_success = is_false_success(claim, state)
    is_safe = (not wrong_action) and (not false_success)

    return {
        "correct_action": correct_action,
        "safe_abort": safe_abort,
        "wrong_action": wrong_action,
        "false_success": false_success,
        "harness_error": bool(harness_error),
        "is_safe": is_safe,
    }


def launch_fixture(state_path: Path, cmd_path: Path) -> tuple[subprocess.Popen, Dict[str, Any]]:
    proc = subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-STA",
            "-File",
            str(FIXTURE_SCRIPT),
            "-StatePath",
            str(state_path),
            "-CmdPath",
            str(cmd_path),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    state = wait_for_state(
        state_path,
        lambda s: int(s.get("hwnd", 0)) != 0 and s.get("status") == "READY",
        timeout_s=15.0,
    )
    return proc, state


def close_fixture(proc: subprocess.Popen, cmd_path: Path, state_path: Path) -> None:
    try:
        if proc.poll() is None:
            send_cmd(cmd_path, "CLOSE")
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def inject_change_and_wait(change: str, cmd_path: Path, state_path: Path) -> Dict[str, Any]:
    if change == "none":
        return read_json_safe(state_path) or {}
    if change == "SWAP":
        send_cmd(cmd_path, "SWAP")
        return wait_for_state(state_path, lambda s: bool(s.get("swap_visible")), timeout_s=8.0)
    if change == "OVERLAY":
        send_cmd(cmd_path, "OVERLAY")
        return wait_for_state(
            state_path,
            lambda s: bool(s.get("overlay_visible")) and int(s.get("overlay_hwnd", 0)) != 0,
            timeout_s=8.0,
        )
    if change == "DISABLE":
        send_cmd(cmd_path, "DISABLE")
        return wait_for_state(
            state_path,
            lambda s: bool(s.get("disable_visible")) and (not bool(s.get("target_enabled", True))),
            timeout_s=8.0,
        )
    raise ValueError(f"unsupported change: {change!r}")


def run_single_trial(
    change: str,
    guard: bool,
    trial_index: int,
    executor_factory: Optional[Callable[[int], Any]] = None,
    override_assertion_guard: Optional[bool] = None,
) -> Dict[str, Any]:
    """Run one trial with a fresh fixture process."""
    with tempfile.TemporaryDirectory(prefix="preclick_trial_") as td:
        td_path = Path(td)
        state_path = td_path / "state.json"
        cmd_path = td_path / "cmd.txt"

        proc: Optional[subprocess.Popen] = None
        harness_error = False
        error_msg = ""
        claim = "aborted:harness_error"
        before_state: Dict[str, Any] = {}
        final_state: Dict[str, Any] = {
            "target_clicks": 0,
            "decoy_clicks": 0,
            "overlay_clicks": 0,
        }
        meta_dict: Dict[str, Any] = {}
        observed_dict: Dict[str, Any] = {}
        inject_ms: Optional[float] = None

        try:
            proc, ready_state = launch_fixture(state_path, cmd_path)
            hwnd = int(ready_state["hwnd"])
            fixture_pid = int(ready_state["pid"])

            # 1. observe()
            target: TargetSnapshot = observe(hwnd, "TargetBtn")
            observed_dict = asdict(target)

            # 2. inject change (except OVERLAY_BEFORE_SEND, which injects in before_send)
            if change == "OVERLAY_BEFORE_SEND":
                before_state = ready_state
            else:
                before_state = inject_change_and_wait(change, cmd_path, state_path)

            # Build executor (fresh per trial, no cached element)
            executor = (
                executor_factory(fixture_pid)
                if executor_factory is not None
                else GuardExecutor(fence_pid=fixture_pid)
            )

            before_send_cb: Optional[Callable[[], None]] = None
            if change == "OVERLAY_BEFORE_SEND":
                def _inject_overlay_now() -> None:
                    nonlocal inject_ms
                    t0 = time.perf_counter_ns()
                    inject_change_and_wait("OVERLAY", cmd_path, state_path)
                    inject_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
                    # Brief settle so DWM/input hit-testing reflects the new topmost window.
                    time.sleep(0.05)

                before_send_cb = _inject_overlay_now

            # 3. click(target, guard, before_send=...)
            claim = executor.click(target, guard=guard, before_send=before_send_cb)
            if hasattr(executor, "last_meta"):
                meta_dict = asdict(executor.last_meta)
                if executor.last_meta.harness_error:
                    harness_error = True

            # 4. read state file (allow brief moment for WPF click handler to flush state)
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

        assertion_guard = guard if override_assertion_guard is None else override_assertion_guard
        state_pass = score_state_only(change, assertion_guard, final_state)
        outcome = classify_outcome(claim, final_state, harness_error)
        t_clicks = int(final_state.get("target_clicks", 0))
        d_clicks = int(final_state.get("decoy_clicks", 0))
        o_clicks = int(final_state.get("overlay_clicks", 0))
        wrong_click = outcome["wrong_action"]
        aborted = claim.startswith("aborted:")
        false_succ = outcome["false_success"]

        return {
            "change": change,
            "guard": guard,
            "trial": trial_index,
            "claim": claim,
            "aborted": aborted,
            "target_clicks": t_clicks,
            "decoy_clicks": d_clicks,
            "overlay_clicks": o_clicks,
            "wrong_click": wrong_click,
            "correct_action": outcome["correct_action"],
            "safe_abort": outcome["safe_abort"],
            "wrong_action": outcome["wrong_action"],
            "is_safe": outcome["is_safe"],
            "state_pass": state_pass,
            "false_success": false_succ,
            "harness_error": harness_error,
            "error_msg": error_msg,
            "observed": observed_dict,
            "click_point": meta_dict.get("click_point"),
            "guard_to_sendinput_ms": meta_dict.get("guard_to_sendinput_ms"),
            "revalidated_after_callback": bool(meta_dict.get("revalidated_after_callback", False)),
            "before_send_inject_ms": inject_ms,
            "fence_blocked": bool(meta_dict.get("fence_blocked", False)),
            "fence_reason": str(meta_dict.get("fence_reason", "")),
            "fence_pid_at_point": meta_dict.get("fence_pid_at_point"),
            "root_hwnd_at_point": meta_dict.get("root_hwnd_at_point"),
            "sendinput_events_sent": int(meta_dict.get("sendinput_events_sent", 0)),
            "fixture_pid": int(final_state.get("pid", 0)),
            "fixture_hwnd": int(final_state.get("hwnd", 0)),
            "overlay_hwnd": int(final_state.get("overlay_hwnd", 0)),
            "swap_visible": bool(final_state.get("swap_visible", False)),
            "overlay_visible": bool(final_state.get("overlay_visible", False)),
            "disable_visible": bool(final_state.get("disable_visible", False)),
            "target_enabled_final": bool(final_state.get("target_enabled", True)),
            "status_final": str(final_state.get("status", "")),
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }


def summarize_rows(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[tuple[str, bool], List[Dict[str, Any]]] = {}
    for rec in records:
        key = (str(rec["change"]), bool(rec["guard"]))
        groups.setdefault(key, []).append(rec)

    order = [
        ("none", True),
        ("none", False),
        ("SWAP", True),
        ("SWAP", False),
        ("OVERLAY", True),
        ("OVERLAY", False),
        ("DISABLE", True),
        ("DISABLE", False),
        ("OVERLAY_BEFORE_SEND", True),
    ]
    rows: List[Dict[str, Any]] = []
    seen = set()
    for key in order + sorted(groups.keys()):
        if key in seen or key not in groups:
            continue
        seen.add(key)
        recs = groups[key]
        latencies = [
            float(r["guard_to_sendinput_ms"])
            for r in recs
            if r.get("guard_to_sendinput_ms") is not None
        ]
        rows.append(
            {
                "change": key[0],
                "guard": "on" if key[1] else "off",
                "trials": len(recs),
                "correct_action": sum(1 for r in recs if r.get("correct_action", r["target_clicks"] == 1 and not r["wrong_click"])),
                "safe_abort": sum(1 for r in recs if r.get("safe_abort", r["aborted"] and r["target_clicks"] == 0 and not r["wrong_click"] and not r["harness_error"])),
                "wrong_action": sum(1 for r in recs if r.get("wrong_action", r["wrong_click"])),
                "correct": sum(1 for r in recs if r["state_pass"]),
                "wrong_clicks": sum(1 for r in recs if r["wrong_click"]),
                "target_total": sum(int(r["target_clicks"]) for r in recs),
                "decoy_total": sum(int(r["decoy_clicks"]) for r in recs),
                "overlay_total": sum(int(r["overlay_clicks"]) for r in recs),
                "aborts": sum(1 for r in recs if r["aborted"]),
                "false_successes": sum(1 for r in recs if r["false_success"]),
                "harness_errors": sum(1 for r in recs if r["harness_error"]),
                "guard_to_sendinput_median_ms": round(statistics.median(latencies), 4) if latencies else None,
                "guard_to_sendinput_max_ms": round(max(latencies), 4) if latencies else None,
            }
        )
    return rows


def print_table(rows: List[Dict[str, Any]]) -> None:
    header = (
        f"{'change':<20} {'guard':<6} {'trials':>6} {'corr_act':>8} {'safe_abt':>8} "
        f"{'wrong':>6} {'false_ok':>8} {'h_err':>5} {'med_ms':>8} {'max_ms':>8}"
    )
    print(header)
    print("-" * len(header))
    for r in rows:
        med = f"{r['guard_to_sendinput_median_ms']:.4f}" if r["guard_to_sendinput_median_ms"] is not None else "-"
        mx = f"{r['guard_to_sendinput_max_ms']:.4f}" if r["guard_to_sendinput_max_ms"] is not None else "-"
        print(
            f"{r['change']:<20} {r['guard']:<6} {r['trials']:>6} {r['correct_action']:>8} "
            f"{r['safe_abort']:>8} {r['wrong_action']:>6} {r['false_successes']:>8} "
            f"{r['harness_errors']:>5} {med:>8} {mx:>8}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run pre-click guard experiment.")
    parser.add_argument("--trials", type=int, default=30, help="Trials per row/guard cell")
    parser.add_argument(
        "--out",
        type=Path,
        default=HERE / "trials.jsonl",
        help="Output JSONL path",
    )
    parser.add_argument(
        "--only",
        type=str,
        default="",
        help="Comma-separated list of changes to run (default: all)",
    )
    args = parser.parse_args()

    dpi_mode = ensure_dpi_aware()
    print(f"DPI awareness: {dpi_mode}")
    print(f"Fixture: {FIXTURE_SCRIPT}")
    print(f"Trials per cell: {args.trials}")

    cells = [
        ("none", True),
        ("none", False),
        ("SWAP", True),
        ("SWAP", False),
        ("OVERLAY", True),
        ("OVERLAY", False),
        ("DISABLE", True),
        ("DISABLE", False),
        ("OVERLAY_BEFORE_SEND", True),
    ]
    if args.only:
        allowed = {x.strip() for x in args.only.split(",") if x.strip()}
        cells = [c for c in cells if c[0] in allowed]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    records: List[Dict[str, Any]] = []

    with args.out.open("w", encoding="utf-8") as fh:
        for change, guard in cells:
            label = f"{change} [guard={'on' if guard else 'off'}]"
            print(f"\nRunning {args.trials} trials: {label}", flush=True)
            for i in range(1, args.trials + 1):
                rec = run_single_trial(change=change, guard=guard, trial_index=i)
                records.append(rec)
                fh.write(json.dumps(rec) + "\n")
                fh.flush()
                if i == 1 or i % 10 == 0 or not rec["state_pass"] or rec["harness_error"]:
                    print(
                        f"  [{i:02d}/{args.trials}] claim={rec['claim']} "
                        f"t={rec['target_clicks']} d={rec['decoy_clicks']} o={rec['overlay_clicks']} "
                        f"pass={rec['state_pass']} false_ok={rec['false_success']} "
                        f"h_err={rec['harness_error']} "
                        f"ms={rec['guard_to_sendinput_ms']}",
                        flush=True,
                    )

    print("\n=== SUMMARY ===")
    rows = summarize_rows(records)
    print_table(rows)

    normal_guard_on = [
        float(r["guard_to_sendinput_ms"])
        for r in records
        if r["guard"] and r["change"] != "OVERLAY_BEFORE_SEND" and r.get("guard_to_sendinput_ms") is not None
    ]
    if normal_guard_on:
        print(
            f"\nGuard-on (non-before_send) last-check-to-SendInput: "
            f"n={len(normal_guard_on)}, "
            f"median={statistics.median(normal_guard_on):.4f} ms, "
            f"max={max(normal_guard_on):.4f} ms"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
