# Local Agent Architecture Evolution Harness

Local-only Windows 11 research harness. It measures fixed, audited operations and inventories host capabilities; it does not execute LLM-generated commands or control the desktop.

## Run (PowerShell)

```powershell
cd 'C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution'
py -3 -m unittest discover -s tests -v
py -3 arch_evolve.py probe
py -3 arch_evolve.py benchmark --trials 3
py -3 arch_evolve.py enumerate
```

## Safety
- All file operations are confined to Python TemporaryDirectory instances.
- PowerShell benchmark runs only `$PSVersionTable.PSVersion.ToString()`.
- No generated shell/Python is executed; no model calls, browser automation, network calls, package installs, system setting changes, or UI actions.
- `human_paced_sendinput` is intentionally excluded; anti-detection/anti-flagging behavior is not implemented. `human_approved_input` is the permitted replacement.
- The llama.cpp endpoint is inventoried but not called by the deterministic benchmark.

## What is measured
Ten real local tasks: temporary file create/read/rename; nested directory traversal; SHA256 integrity; JSON required-field validation; allowlisted read-only PowerShell version query; exact SymPy equation; SQLite WAL commit/rollback; Python subprocess success/timeout/nonzero handling; read-only Windows UIA top-level tree enumeration; synthetic image frame-difference detection. Three trials by default. Latency is measured; `tracemalloc` is Python allocation peak, not whole-process RAM.

## Architecture search status
The four-gene space contains 192 combinations. Enumeration and static coherence checks are supported. A genome is **not assigned fitness** merely because its gene names sound promising. End-to-end ranking is blocked until each candidate's perception, routing, actuation and verification adapters are implemented and exercised against the same interactive task suite. The baseline `uia_tree + raw_text_prompt + cmd_first + exit_code_and_hash_diff` is not considered fully runnable until UIA observation and actual goal-based verification are integrated.

## Capability caveats
Host probes distinguish installed libraries, runtime type availability and tested behavior. Windows UI Automation can be queried read-only through the .NET UIAutomation assemblies; event hooks, OCR recognition and end-to-end actuation are not claimed as working by this harness. Screen-diff prerequisites (Pillow/NumPy) do not prove OCR.


### Additional Windows observation probes

Run the event observer with:

    py -3 win_event_probe.py

win_event_probe.py is a 9-second, dependency-free Win32 window-event probe. See win_event_probe_report.json and browser_uia_probe_report.json for measured limitations. The browser probe indicates that Chromium page content was exposed in a disposable profile with --force-renderer-accessibility; the normal Chrome session was not changed.

## Stage 2 capability evidence

See stage2_capability_report.json and the Stage 2 section in RESULTS.md for the Windows OCR matrix, repeatable Chrome UIA InvokePattern tests, SendInput fallback, and 3/3 four-layer end-to-end fixture results.

## Separate local Windows agent model benchmark

`local_windows_agent_benchmark/` is a separate model-driven evaluation track; it is not the deterministic `arch_evolve.py` harness described above. It runs local llama.cpp models against the T01-T20 task suite, applies independent strict scorers, and records agent completion claims separately from verified outcomes.

Validation commands (Python 3.10+):

```powershell
py -3 -m pytest -q
py -3 local_windows_agent_benchmark/test_strict_scorers.py
py -3 local_windows_agent_benchmark/test_solvability.py
```

`test_solvability.py` uses a deterministic reference solver to establish that all 20 task fixtures are solvable with the exposed tools and configured limits. Its 88/88 result is **not** an LLM success rate. See `local_windows_agent_benchmark/SCORER_FIX_REPORT.md` and `SOLVABLE_FIX_REPORT.md` for adversarial scorer checks and the recorded model comparison. The latest P0/P2 run scored 16/88 and 14/88 respectively; it does not demonstrate a P2 improvement.
