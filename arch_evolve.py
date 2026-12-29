from __future__ import annotations
import argparse, csv, hashlib, itertools, json, os, platform, sqlite3, subprocess, sys, tempfile, time, tracemalloc, uuid
from dataclasses import dataclass, asdict
from pathlib import Path

GENES = {
    "P": ["uia_tree", "frame_diff_ocr", "win32_event_stream", "hybrid_signal_gate"],
    "R": ["raw_text_prompt", "delta_only_graph", "tier_router", "compiled_macro"],
    "A": ["cmd_first", "uia_invoke", "human_approved_input"],
    "V": ["exit_code_and_hash_diff", "puct_sqlite_memory", "reversible_checkpoint", "human_pause"],
}
BASELINE = {"P":"uia_tree", "R":"raw_text_prompt", "A":"cmd_first", "V":"exit_code_and_hash_diff"}
ROOT = Path(__file__).resolve().parent
DB = ROOT / "arch_evolve.db"

@dataclass
class TaskResult:
    name: str
    passed: bool
    elapsed_ms: float
    detail: str


def powershell(script: str, timeout: float = 8.0) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script], capture_output=True, text=True, timeout=timeout)


def _probe_frame_diff(modules: dict) -> dict:
    try:
        import numpy as np
        a=np.zeros((16,16),dtype=np.uint8); b=a.copy(); b[4:8,4:8]=255
        changed=bool(np.count_nonzero(np.abs(a.astype(np.int16)-b.astype(np.int16))))
        return {"available": True, "tested_on_synthetic_frames": changed}
    except Exception as e:
        return {"available": False, "tested_on_synthetic_frames": False, "error": str(e)}


def probe_host() -> dict:
    modules = {}
    for name in ("win32gui", "PIL", "numpy", "sympy", "comtypes", "pywinauto", "uiautomation"):
        try:
            __import__(name); modules[name] = True
        except Exception:
            modules[name] = False
    ps = powershell("Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes; $r=[System.Windows.Automation.AutomationElement]::RootElement; $c=$r.FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition); [pscustomobject]@{count=$c.Count;names=@(for($i=0;$i -lt [Math]::Min(5,$c.Count);$i++){$c.Item($i).Current.Name})}|ConvertTo-Json -Compress")
    try: uia = json.loads(ps.stdout.strip()) if ps.returncode == 0 else {"error": ps.stderr.strip()}
    except Exception: uia = {"error": ps.stdout + ps.stderr}
    hook = False
    try:
        import win32gui
        hook = hasattr(win32gui, "SetWinEventHook")
    except Exception: pass
    ocr_type = powershell("try {[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null; 'available'} catch {'unavailable'}").stdout.strip()
    return {
        "os": platform.platform(), "python": sys.version.split()[0], "modules": modules,
        "uia_dotnet_readonly": {"available": bool(uia.get("count", 0)), "probe": uia},
        "win32_event_hook": {"available": hook, "tested": False},
        "screen_diff": _probe_frame_diff(modules),
        "windows_ocr": {"runtime_type": ocr_type, "end_to_end_ocr_tested": False},
        "llama_cpp": {"url": "http://127.0.0.1:8089", "model_probe": "not used by deterministic benchmark"},
    }


def run_task(name: str) -> TaskResult:
    start = time.perf_counter()
    detail = ""
    passed = False
    try:
        with tempfile.TemporaryDirectory(prefix="arch-evolve-") as td:
            d = Path(td)
            if name == "file_create_read_rename":
                a, b = d/"a.txt", d/"b.txt"; a.write_text("agent-benchmark", encoding="utf-8"); assert a.read_text(encoding="utf-8")=="agent-benchmark"; a.rename(b); assert b.read_text(encoding="utf-8")=="agent-benchmark"; passed=True; detail="create/read/rename/read verified"
            elif name == "nested_directory_traversal":
                for p in ("a/x.txt","a/b/y.txt","c/z.txt"):
                    q=d/p; q.parent.mkdir(parents=True,exist_ok=True); q.write_text(p,encoding="utf-8")
                got=sorted(str(p.relative_to(d)).replace("\\","/") for p in d.rglob("*.txt")); assert got==["a/b/y.txt","a/x.txt","c/z.txt"]; passed=True; detail=f"found {len(got)} expected files"
            elif name == "sha256_integrity":
                data=(b"local-agent-integrity\x00"*8192); p=d/"payload.bin"; p.write_bytes(data); expected=hashlib.sha256(data).hexdigest(); actual=hashlib.sha256(p.read_bytes()).hexdigest(); assert actual==expected; passed=True; detail=f"sha256={actual[:16]}…"
            elif name == "json_schema_validation":
                payload={"goal":"test","actions":[{"type":"uia_invoke","element_id":"42"}]}; raw=json.dumps(payload); obj=json.loads(raw); assert isinstance(obj.get("goal"),str) and isinstance(obj.get("actions"),list) and all(set(x)>={"type","element_id"} for x in obj["actions"]); passed=True; detail="JSON round-trip and required-field checks passed"
            elif name == "powershell_allowlisted_readonly":
                cp=powershell("$PSVersionTable.PSVersion.ToString()", timeout=8); assert cp.returncode==0 and cp.stdout.strip(); passed=True; detail=f"PowerShell {cp.stdout.strip()}"
            elif name == "sympy_exact_equation":
                import sympy as sp
                x=sp.symbols("x"); roots=sp.solve(sp.Eq(3*x+7,22),x); assert roots==[sp.Integer(5)]; passed=True; detail=f"exact roots={roots}"
            elif name == "sqlite_wal_transaction":
                db=d/"test.db"; c=sqlite3.connect(db); c.execute("PRAGMA journal_mode=WAL"); c.execute("CREATE TABLE t(k TEXT PRIMARY KEY,v INTEGER)"); c.execute("INSERT INTO t VALUES('a',1)"); c.commit()
                try:
                    c.execute("INSERT INTO t VALUES('b',2)"); c.rollback()
                except Exception: c.rollback(); raise
                rows=c.execute("SELECT k,v FROM t ORDER BY k").fetchall(); c.close(); assert rows==[("a",1)]; passed=True; detail="WAL commit persisted; rollback isolated"
            elif name == "uia_readonly_snapshot":
                cp=powershell("Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes; $r=[System.Windows.Automation.AutomationElement]::RootElement; $c=$r.FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition); [pscustomobject]@{count=$c.Count}|ConvertTo-Json -Compress", timeout=8)
                data=json.loads(cp.stdout.strip()); assert cp.returncode==0 and data["count"]>0; passed=True; detail="read-only UIA top-level elements="+str(data["count"])
            elif name == "synthetic_frame_diff":
                import numpy as np
                a=np.zeros((32,32),dtype=np.uint8); b=a.copy(); b[8:16,8:16]=255
                delta=np.abs(a.astype(np.int16)-b.astype(np.int16)); changed=int(np.count_nonzero(delta)); assert changed==64; passed=True; detail=f"synthetic changed pixels={changed}"
            elif name == "python_subprocess_timeout_error":
                ok=subprocess.run([sys.executable,"-c","print('ok')"],capture_output=True,text=True,timeout=4); assert ok.returncode==0 and ok.stdout.strip()=="ok"
                try: subprocess.run([sys.executable,"-c","import time; time.sleep(2)"],capture_output=True,text=True,timeout=.25); raise AssertionError("timeout was not enforced")
                except subprocess.TimeoutExpired: pass
                bad=subprocess.run([sys.executable,"-c","raise SystemExit(3)"],capture_output=True,text=True,timeout=4); assert bad.returncode==3
                passed=True; detail="success, timeout and nonzero exit handled"
            else: raise ValueError(f"unknown task: {name}")
    except Exception as e:
        detail=f"{type(e).__name__}: {e}"
    return TaskResult(name, passed, (time.perf_counter()-start)*1000, detail)

TASKS=["file_create_read_rename","nested_directory_traversal","sha256_integrity","json_schema_validation","powershell_allowlisted_readonly","sympy_exact_equation","sqlite_wal_transaction","python_subprocess_timeout_error","uia_readonly_snapshot","synthetic_frame_diff"]


def genomes():
    for p,r,a,v in itertools.product(GENES["P"],GENES["R"],GENES["A"],GENES["V"]):
        yield {"P":p,"R":r,"A":a,"V":v}


def hard_gate(g: dict) -> tuple[bool,str]:
    if set(g) != {"P","R","A","V"}: return False,"invalid genome fields"
    if any(g[k] not in GENES[k] for k in GENES): return False,"unknown gene value"
    if g["A"] == "human_paced_sendinput": return False,"anti-detection input strategy prohibited"
    if g["A"] == "uia_invoke" and g["P"] not in ("uia_tree","hybrid_signal_gate"): return False,"UIA actuation lacks UIA observation"
    return True,"constraints passed; runtime adapters still require capability validation"


def fitness_key(safety_ok: bool, pass_rate: float, median_latency_ms: float, peak_memory_bytes: int) -> tuple:
    """Lexicographic objective: hard safety gate, pass rate, latency, then memory."""
    if not safety_ok:
        return (0, -1.0, float("-inf"), float("-inf"))
    return (1, float(pass_rate), -float(median_latency_ms), -int(peak_memory_bytes))


def init_db(path=DB):
    c=sqlite3.connect(path); c.execute("PRAGMA journal_mode=WAL")
    c.executescript("CREATE TABLE IF NOT EXISTS genomes(genome_id TEXT PRIMARY KEY, genome_json TEXT NOT NULL, parent_id TEXT, mutation TEXT, gate_pass INTEGER NOT NULL, gate_reason TEXT NOT NULL); CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, genome_id TEXT, started_at TEXT DEFAULT CURRENT_TIMESTAMP, trials INTEGER, pass_count INTEGER, task_count INTEGER, median_ms REAL, peak_python_bytes INTEGER, status TEXT); CREATE TABLE IF NOT EXISTS task_results(run_id TEXT, task_name TEXT, trial INTEGER, passed INTEGER, elapsed_ms REAL, detail TEXT);")
    c.commit(); return c


def run_benchmark(trials=3, db_path=DB):
    results=[]; tracemalloc.start()
    for trial in range(1,trials+1):
        for name in TASKS: results.append((trial,run_task(name)))
    _,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
    passed=sum(r.passed for _,r in results); latencies=[r.elapsed_ms for _,r in results]
    run_id=str(uuid.uuid4()); c=init_db(db_path)
    genome_id="CLI-BASELINE"
    c.execute("INSERT OR IGNORE INTO genomes VALUES(?,?,?,?,?,?)",(genome_id,json.dumps({"P":"non-GUI/OS","R":"fixed deterministic tests","A":"cmd_first","V":"assertions+hashes"},sort_keys=True),None,"measured CLI-only baseline",1,"safe fixed test adapters"))
    c.execute("INSERT INTO runs(run_id,genome_id,trials,pass_count,task_count,median_ms,peak_python_bytes,status) VALUES(?,?,?,?,?,?,?,?)",(run_id,genome_id,trials,passed,len(results),sorted(latencies)[len(latencies)//2],peak,"PASS" if passed==len(results) else "PARTIAL"))
    for trial,r in results: c.execute("INSERT INTO task_results VALUES(?,?,?,?,?,?)",(run_id,r.name,trial,int(r.passed),r.elapsed_ms,r.detail))
    c.commit(); c.close()
    payload={"run_id":run_id,"trials":trials,"tasks_per_trial":len(TASKS),"passed":passed,"total":len(results),"pass_rate":passed/len(results),"median_latency_ms":sorted(latencies)[len(latencies)//2],"peak_python_tracemalloc_bytes":peak,"results":[{"trial":t,**asdict(r)} for t,r in results]}
    (ROOT/"benchmark_report.json").write_text(json.dumps(payload,indent=2),encoding="utf-8")
    with (ROOT/"benchmark_report.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=["trial","name","passed","elapsed_ms","detail"]); w.writeheader(); [w.writerow({"trial":t,**asdict(r)}) for t,r in results]
    return payload


def register_genomes(db_path=DB):
    c=init_db(db_path); count=0; eligible=0
    for g in genomes():
        ok,why=hard_gate(g); gid=hashlib.sha256(json.dumps(g,sort_keys=True).encode()).hexdigest()[:16]
        c.execute("INSERT OR IGNORE INTO genomes VALUES(?,?,?,?,?,?)",(gid,json.dumps(g,sort_keys=True),None,"exhaustive enumeration",int(ok),why)); count+=1; eligible+=int(ok)
    c.commit(); c.close(); return {"enumerated":count,"passed_static_gate":eligible,"blocked":count-eligible,"note":"Static genome validity is not runtime fitness. No genome is ranked until all required adapters and end-to-end tasks are implemented."}


def main():
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest="cmd",required=True)
    sub.add_parser("probe"); b=sub.add_parser("benchmark"); b.add_argument("--trials",type=int,default=3)
    sub.add_parser("enumerate"); sub.add_parser("report")
    args=ap.parse_args()
    if args.cmd=="probe": print(json.dumps(probe_host(),indent=2))
    elif args.cmd=="benchmark": print(json.dumps(run_benchmark(args.trials),indent=2))
    elif args.cmd=="enumerate": print(json.dumps(register_genomes(),indent=2))
    elif args.cmd=="report":
        print((ROOT/"benchmark_report.json").read_text(encoding="utf-8") if (ROOT/"benchmark_report.json").exists() else "No benchmark report yet")

if __name__=="__main__": main()

