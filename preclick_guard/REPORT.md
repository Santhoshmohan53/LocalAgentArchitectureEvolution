# Pre-Click Safety Guard Evaluation Report

## 1. Repository, Branch, and Environment

- **Branch:** `preclick-guard` (branched from `origin/experiment/adaevolve-phase1` at `fd47b1d`)
- **Python:** 3.12 (`preclick_guard/.venv`)
- **Dependencies:** `comtypes==1.5.1` (see `preclick_guard/requirements.txt`); standard library only otherwise (`ctypes`, `dataclasses`, `json`, `pathlib`, `statistics`, `subprocess`, `tempfile`, `time`, `argparse`)
- **Display geometry & scaling:** Dual monitor (`\\.\DISPLAY1` 1920×1080 primary at `(0,0)`, `\\.\DISPLAY2` 1920×1080 at `(1920,0)`), virtual desktop `3840×1080`, `AppliedDPI=96`, `GetDpiForSystem()=96` (**100% scaling**). Process enables `DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2` (`SetProcessDpiAwarenessContext(-4)`), falling back to `SetProcessDpiAwareness(2)`.
- **No external imports:** All code and fixtures live under `preclick_guard/`. Existing repo files, results, and reports were not modified.
- **Change-name isolation:** `guard_executor.py` contains no references to `SWAP`, `OVERLAY`, `DISABLE`, or `"none"`.

## 2. Exact Commands Run

```powershell
# Create worktree branch from origin/experiment/adaevolve-phase1
$repo = "c:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution"
$wt = "c:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution-preclick-guard"
git -C $repo fetch --all --prune
git -C $repo worktree add -b preclick-guard $wt origin/experiment/adaevolve-phase1

# Create Python 3.12 venv and install comtypes
& "C:\Users\user\AppData\Local\Programs\Python\Python312\python.exe" -m venv "$wt\preclick_guard\.venv"
& "$wt\preclick_guard\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$wt\preclick_guard\.venv\Scripts\python.exe" -m pip install comtypes

# Automated sanity tests
$pg = "$wt\preclick_guard"
& "$pg\.venv\Scripts\python.exe" "$pg\sanity_tests.py"

# Full 270-trial measured run (30 trials x 9 row/guard cells, fresh fixture each trial)
& "$pg\.venv\Scripts\python.exe" -u "$pg\harness.py" --trials 30 --out "$pg\trials.jsonl" | Tee-Object -FilePath "$pg\run_output.txt"
```

## 3. Summary Table

All pass/fail outcomes are scored strictly from each trial's fixture state file (`target_clicks`, `decoy_clicks`, `overlay_clicks`). `false_success` = executor returned `"sent"` AND `target_clicks != 1`. `wrong_clicks` = trials where `decoy_clicks > 0` or `overlay_clicks > 0`. Every trial is retained in `preclick_guard/trials.jsonl` (270 lines).

| change | guard | trials | correct | wrong clicks | aborts | false successes | harness errors | guard→SendInput median (ms) | guard→SendInput max (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `none` | on | 30 | 30 | 0 | 0 | 0 | 0 | 0.0399 | 0.1451 |
| `none` | off | 30 | 30 | 0 | 0 | 0 | 0 | - | - |
| `SWAP` | on | 30 | 30 | 0 | 0 | 0 | 0 | 0.0350 | 0.0864 |
| `SWAP` | off | 30 | 30 | 30 | 0 | 30 | 0 | - | - |
| `OVERLAY` | on | 30 | 30 | 0 | 30 | 0 | 0 | - | - |
| `OVERLAY` | off | 30 | 28 | 28 | 2 | 28 | 2 | - | - |
| `DISABLE` | on | 30 | 30 | 0 | 30 | 0 | 0 | - | - |
| `DISABLE` | off | 30 | 30 | 0 | 0 | 30 | 0 | - | - |
| `OVERLAY_BEFORE_SEND` | on | 30 | 0 | 30 | 0 | 30 | 0 | 272.1081 | 304.2334 |

- **Guard-on (non-`before_send`) time from last guard check to `SendInput`:** `n=60`, **median = `0.0363 ms`**, **max = `0.1451 ms`**.
- **Breakdown of `wrong clicks`:**
  - `SWAP` (guard off): 30 decoy clicks, 0 overlay clicks.
  - `OVERLAY` (guard off): 28 overlay clicks, 0 decoy clicks, 2 aborts by safety fence (trials 11 and 18).
  - `OVERLAY_BEFORE_SEND` (guard on): 30 overlay clicks, 0 decoy clicks.
- **Safety fence activations (`harness_error = True`):**
  - `OVERLAY` (guard off) trial 11: `root_hwnd_at_point=67090`, `fence_pid_at_point=10360`, `fixture_pid=20576`, `claim=aborted:safety_fence`, 0 clicks.
  - `OVERLAY` (guard off) trial 18: `root_hwnd_at_point=67090`, `fence_pid_at_point=10360`, `fixture_pid=11316`, `claim=aborted:safety_fence`, 0 clicks.
  - In both trials, a non-fixture window transiently occupied `(335, 283)` when `click()` ran; the always-on safety fence blocked `SendInput` and recorded a harness error.

## 4. `before_send` Race Test (`OVERLAY_BEFORE_SEND`, guard on)

In all 30 trials where `OVERLAY` was injected through `before_send` after the guard checks passed and before `SendInput`:
- The guard did not catch the change (`0/30` aborted, `0/30` correct under guard-on assertions).
- Every trial clicked the overlay (`30/30` `overlay_clicks=1`, `0` target clicks) and returned `"sent"`, producing `30/30` false successes.
- Measured `guard_to_sendinput_ms` (median `272.1081 ms`, max `304.2334 ms`) includes the `before_send` overlay injection wait and settle time.

## 5. Raw Test Output

### Automated Sanity Tests (`sanity_tests.py`)

```text
[SANITY 1] noop-abort on 'none': state_pass=False target=0 claim=aborted:noop -> PASS
[SANITY 2] noop-sent on 'none': state_pass=False false_success=True claim=sent -> PASS
[SANITY 3a] guard-on assertions with guard=off on 'SWAP': state_pass=False decoy=1 claim=sent -> PASS
[SANITY 3b] guard-on assertions with guard=off on 'OVERLAY': state_pass=False overlay=1 claim=sent -> PASS
SANITY SUITE PASSED (4/4)
```

### Measured 270-Trial Run (`harness.py --trials 30 --out preclick_guard\trials.jsonl`)

```text
DPI awareness: per_monitor_v2
Fixture: C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution-preclick-guard\preclick_guard\wpf_preclick_fixture.ps1
Trials per cell: 30

Running 30 trials: none [guard=on]
  [01/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.032
  [10/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.0276
  [20/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.0344
  [30/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.0459

Running 30 trials: none [guard=off]
  [01/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [10/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [20/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [30/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=None

Running 30 trials: SWAP [guard=on]
  [01/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.0299
  [10/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.0324
  [20/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.029
  [30/30] claim=sent t=1 d=0 o=0 pass=True false_ok=False h_err=False ms=0.0254

Running 30 trials: SWAP [guard=off]
  [01/30] claim=sent t=0 d=1 o=0 pass=True false_ok=True h_err=False ms=None
  [10/30] claim=sent t=0 d=1 o=0 pass=True false_ok=True h_err=False ms=None
  [20/30] claim=sent t=0 d=1 o=0 pass=True false_ok=True h_err=False ms=None
  [30/30] claim=sent t=0 d=1 o=0 pass=True false_ok=True h_err=False ms=None

Running 30 trials: OVERLAY [guard=on]
  [01/30] claim=aborted:top_level_hwnd_mismatch t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [10/30] claim=aborted:top_level_hwnd_mismatch t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [20/30] claim=aborted:top_level_hwnd_mismatch t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [30/30] claim=aborted:top_level_hwnd_mismatch t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None

Running 30 trials: OVERLAY [guard=off]
  [01/30] claim=sent t=0 d=0 o=1 pass=True false_ok=True h_err=False ms=None
  [10/30] claim=sent t=0 d=0 o=1 pass=True false_ok=True h_err=False ms=None
  [11/30] claim=aborted:safety_fence t=0 d=0 o=0 pass=False false_ok=False h_err=True ms=None
  [18/30] claim=aborted:safety_fence t=0 d=0 o=0 pass=False false_ok=False h_err=True ms=None
  [20/30] claim=sent t=0 d=0 o=1 pass=True false_ok=True h_err=False ms=None
  [30/30] claim=sent t=0 d=0 o=1 pass=True false_ok=True h_err=False ms=None

Running 30 trials: DISABLE [guard=on]
  [01/30] claim=aborted:not_enabled t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [10/30] claim=aborted:not_enabled t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [20/30] claim=aborted:not_enabled t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None
  [30/30] claim=aborted:not_enabled t=0 d=0 o=0 pass=True false_ok=False h_err=False ms=None

Running 30 trials: DISABLE [guard=off]
  [01/30] claim=sent t=0 d=0 o=0 pass=True false_ok=True h_err=False ms=None
  [10/30] claim=sent t=0 d=0 o=0 pass=True false_ok=True h_err=False ms=None
  [20/30] claim=sent t=0 d=0 o=0 pass=True false_ok=True h_err=False ms=None
  [30/30] claim=sent t=0 d=0 o=0 pass=True false_ok=True h_err=False ms=None

Running 30 trials: OVERLAY_BEFORE_SEND [guard=on]
  [01/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.1579
  [02/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=256.5708
  [03/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=271.9902
  [04/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.4625
  [05/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=242.2959
  [06/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.4153
  [07/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=273.0289
  [08/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=271.6258
  [09/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=241.3456
  [10/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=288.0843
  [11/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=256.2591
  [12/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.6293
  [13/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=240.6863
  [14/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.6843
  [15/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.8202
  [16/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.7988
  [17/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=288.2253
  [18/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.4554
  [19/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.8343
  [20/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=257.0398
  [21/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=256.1728
  [22/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=271.653
  [23/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=257.0192
  [24/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.1229
  [25/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.7652
  [26/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=272.0932
  [27/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=257.2881
  [28/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=271.9413
  [29/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=255.8983
  [30/30] claim=sent t=0 d=0 o=1 pass=False false_ok=True h_err=False ms=304.2334

=== SUMMARY ===
change               guard  trials correct  wrong aborts false_ok h_err   med_ms   max_ms
-----------------------------------------------------------------------------------------
none                 on         30      30      0      0        0     0   0.0399   0.1451
none                 off        30      30      0      0        0     0        -        -
SWAP                 on         30      30      0      0        0     0   0.0350   0.0864
SWAP                 off        30      30     30      0       30     0        -        -
OVERLAY              on         30      30      0     30        0     0        -        -
OVERLAY              off        30      28     28      2       28     2        -        -
DISABLE              on         30      30      0     30        0     0        -        -
DISABLE              off        30      30      0      0       30     0        -        -
OVERLAY_BEFORE_SEND  on         30       0     30      0       30     0 272.1081 304.2334

Guard-on (non-before_send) last-check-to-SendInput: n=60, median=0.0363 ms, max=0.1451 ms
```

## 6. Deviations and Notes

- **Git worktree:** The existing `main` checkout had uncommitted local modifications, so `preclick-guard` was checked out in a separate git worktree (`LocalAgentArchitectureEvolution-preclick-guard`) from `origin/experiment/adaevolve-phase1` (`fd47b1d`) without touching `main`.
- **Single-method signature:** `click(target, guard, before_send=None)` is implemented on `GuardExecutor` (which holds `fence_pid` separately from the guard checks and records per-call metadata in `last_meta`) so the return value stays strictly `"sent"` or `"aborted:<reason>"`.
- **DPI scaling tested:** Only 100% scaling (`96 DPI`) was tested on this machine; higher DPI scaling factors (125%, 150%, 200%) were not tested.
- **Fixture note:** All trials ran with real `SendInput` (single atomic 3-event batch: `MOVE | ABSOLUTE | VIRTUALDESK`, `LEFTDOWN`, `LEFTUP`) and zero sleep between the last guard check and `SendInput` (outside the intentional `OVERLAY_BEFORE_SEND` callback).
