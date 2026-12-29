# Reproducible Run Instructions

## Pinned Source Commits
- **Baseline repository:** `https://github.com/Santhoshmohan53/LocalAgentArchitectureEvolution` @ `c91227c6e6008ea4bac7af7fced8bd6696875fba` (unmodified)
- **SkyDiscover (AdaEvolve / EvoX):** `https://github.com/skydiscover-ai/skydiscover` @ `3fa5da1`

## Environment Setup (Isolated `uv` Virtualenv — Zero Global Installs)
```powershell
cd "c:\Users\user\Documents\My Workspace\adaevolve_experiment"
git clone --depth 1 https://github.com/skydiscover-ai/skydiscover.git repos\skydiscover
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe "openai>=1.0.0" "pyyaml>=6.0" "tqdm>=4.64.0" "numpy>=1.22.0" "python-dotenv>=1.2.1"
uv pip install --python .venv\Scripts\python.exe --no-deps -e repos\skydiscover
```

## Run Stages
```powershell
# 1. Verify upgraded 9-probe Evaluator v2 (real WPF + disposable Chrome)
.venv\Scripts\python.exe harness\verify_evaluator_v2.py

# 2. Run Stage C pilot (4 WPF fixtures + 10 Qwen 3.5 4B CPU iterations)
.venv\Scripts\python.exe harness\run_pilot.py

# 3. Run Stage D main search (11 seed families F0..F10 + 20 AdaEvolve iterations)
.venv\Scripts\python.exe harness\run_stage_d.py

# 4. Run Stage E validation (5 executable adapters x 3 fresh uncached trials x 9 tasks)
.venv\Scripts\python.exe harness\run_stage_e.py
```

*Note:* `run_pilot.py` and `run_stage_d.py` auto-start and cleanly terminate CPU-only `llama-server.exe` (`C:\AI\models\qwen3.5-4b.gguf`) on `127.0.0.1:8090` without modifying existing `:8089` services. Chrome probes use isolated temporary `--user-data-dir` profiles and loopback `127.0.0.1` HTML fixtures.
