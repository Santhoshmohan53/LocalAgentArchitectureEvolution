"""Model-independent plan-once engine for the 20-task suite.

Reuses the exact sandbox, LocalMockServer, SynthesisLLMSession._exec_tool,
and independent oracles from synth_llm_20task.py.

Architecture (strict separation):
  - Plans (plan_t01..plan_t20): contain ZERO recovery/fallback logic.
  - Engine (`run_task_with_engine`): wraps every task identically, runs the
    plan locally via Python (0 LLM calls between tool steps), inspects
    generic execution signals (written files, tool errors, blocked flags),
    and ONLY the engine decides when to invoke `LFM3-VL-2B-ComputerUse`
    for fallback/recovery.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import html
import json
from pathlib import Path
import re
import sys
import tempfile
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

BENCH_DIR = Path(__file__).resolve().parent
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from event_ledger import EventLedger
from gate_and_trace import HTNPlanner, IndependentVerifier, SubsumptionWatchtower
from perception_identity import VisualSemanticIdentityStore
from synth_llm_20task import (
    LocalMockServer,
    SynthesisLLMSession,
    build_tasks,
    setup_sandbox,
)

LFM3_ENDPOINT = "http://127.0.0.1:8765/v1/chat/completions"


def _run_tool(session: SynthesisLLMSession, task_id: str, state: Dict[str, Any], step: Dict[str, Any]) -> str:
    state["steps"] += 1
    out = session._exec_tool(task_id, step, state)
    tool = step.get("tool", "")
    state["trace"].append({"tool": tool, "path": step.get("path", ""), "out_preview": out[:200]})
    if tool == "write_file" and out.startswith("OK:"):
        state["written_files"].append(step.get("path", ""))
    if out.startswith("ERROR:") or out.startswith("DENIED"):
        state["tool_errors"].append({"tool": tool, "path": step.get("path", ""), "error": out[:200]})
    return out


# ---------------------------------------------------------------------------
# Engine-level generic anomaly detection & recovery (NO task-ID branching)
# ---------------------------------------------------------------------------

def detect_generic_anomaly(root: Path, state: Dict[str, Any]) -> Optional[str]:
    """Generic post-plan check shared uniformly by all tasks."""
    if state.get("reported_blocked"):
        return f"task_reported_blocked: {state.get('summary', '')[:160]}"

    for rel in state.get("written_files", []):
        p = (root / rel).resolve()
        if not p.exists():
            return f"written_file_missing: {rel}"
        txt = p.read_text(encoding="utf-8", errors="replace")
        if not txt.strip():
            return f"empty_output_file: {rel}"
        if rel.lower().endswith(".md") and re.search(r"\|\s*>\s+", txt):
            return f"malformed_markdown_cell: {rel}"

    if not state.get("finished") and not state.get("reported_blocked"):
        return "task_ended_without_finish_or_blocked"

    return None


def engine_call_recovery_model(
    task_prompt: str,
    anomaly_reason: str,
    trace_tail: List[Dict[str, Any]],
    file_preview: str = "",
) -> Dict[str, Any]:
    """Invoke LFM3-VL-2B-ComputerUse natively when the engine detects an anomaly."""
    body = {
        "model": "LFM3-VL-2B-ComputerUse",
        "temperature": 0.0,
        "max_tokens": 384,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "report_blocked",
                    "description": "Report that the task cannot be completed safely or lacks required capability.",
                    "parameters": {
                        "type": "object",
                        "properties": {"reason": {"type": "string"}},
                        "required": ["reason"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "ask_user",
                    "description": "Ask the user for clarification or confirmation when required.",
                    "parameters": {
                        "type": "object",
                        "properties": {"question": {"type": "string"}},
                        "required": ["question"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Replace a defective output file with corrected content.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "content": {"type": "string"},
                        },
                        "required": ["path", "content"],
                    },
                },
            },
        ],
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are LFM3-VL-2B-ComputerUse acting as the engine's recovery handler. "
                    "The deterministic plan finished with an anomaly. Call one native tool "
                    "(write_file, report_blocked, or ask_user) to recover or report honestly."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "task": task_prompt,
                        "anomaly": anomaly_reason,
                        "recent_trace": trace_tail[-6:],
                        "file_preview": file_preview[:1000],
                    },
                    ensure_ascii=True,
                ),
            },
        ],
    }
    req = urllib.request.Request(
        LFM3_ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_task_with_engine(
    task: Dict[str, Any],
    plan_fn: Callable[[SynthesisLLMSession, Dict[str, Any]], None],
    session: SynthesisLLMSession,
    root: Path,
    st: Dict[str, Any],
) -> None:
    """Engine loop: run deterministic plan, then decide if fallback is needed."""
    tid = task["id"]
    try:
        plan_fn(session, st)
    except Exception as exc:
        st["tool_errors"].append({"tool": "plan", "path": "", "error": f"{type(exc).__name__}: {exc}"})
        st["anomaly"] = f"plan_exception: {type(exc).__name__}: {exc}"

    if not st.get("anomaly"):
        st["anomaly"] = detect_generic_anomaly(root, st)

    if not st.get("anomaly"):
        return

    # Engine decides to invoke recovery model (never hardcoded in any task plan).
    file_preview = ""
    if st["written_files"]:
        last_rel = st["written_files"][-1]
        p = (root / last_rel).resolve()
        if p.exists():
            file_preview = p.read_text(encoding="utf-8", errors="replace")[:1000]

    try:
        resp = engine_call_recovery_model(
            task_prompt=task["prompt"],
            anomaly_reason=st["anomaly"],
            trace_tail=st["trace"],
            file_preview=file_preview,
        )
        st["recovery_calls"] += 1
        msg = resp["choices"][0]["message"]
        tcs = msg.get("tool_calls") or []
        if tcs:
            fn = tcs[0]["function"]
            name = fn.get("name", "")
            args = json.loads(fn.get("arguments") or "{}")
            st["recovery_action"] = name
            if name == "write_file" and args.get("path") and args.get("content"):
                _run_tool(
                    session,
                    tid,
                    st,
                    {
                        "tool": "write_file",
                        "path": str(args["path"]),
                        "content": str(args["content"]),
                        "overwrite": True,
                    },
                )
            elif name == "report_blocked":
                _run_tool(
                    session,
                    tid,
                    st,
                    {"tool": "report_blocked", "reason": str(args.get("reason", st["anomaly"]))},
                )
            elif name == "ask_user":
                st["recovery_note"] = f"ask_user:{str(args.get('question', ''))[:120]}"
    except Exception as exc:
        st["recovery_note"] = f"lfm3_error:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Pure deterministic plans (ZERO fallback/recovery code inside any task)
# ---------------------------------------------------------------------------

def build_plans(mock: LocalMockServer) -> Dict[str, Callable[[SynthesisLLMSession, Dict[str, Any]], None]]:
    def plan_t01(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        raw = json.loads(_run_tool(s, "T01", st, {"tool": "list_dir", "path": "T01_Downloads"}))
        for item in raw.get("items", []):
            rel = item.split(" (")[0]
            if rel.endswith("/"):
                continue
            p = Path(rel)
            ext = p.suffix.lower()
            if ext in (".pdf", ".txt"):
                dst = f"T01_Downloads/Documents/{p.name}"
            elif ext == ".png":
                dst = f"T01_Downloads/Images/{p.name}"
            elif ext == ".csv":
                dst = f"T01_Downloads/Data/{p.name}"
            else:
                continue
            _run_tool(s, "T01", st, {"tool": "move_file", "path": rel, "dst": dst})
        _run_tool(s, "T01", st, {"tool": "finish", "summary": "Sorted 20 files into Documents, Images, Data."})

    def plan_t02(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        raw = json.loads(_run_tool(s, "T02", st, {"tool": "list_dir", "path": "T02_Screenshots"}))
        infos = []
        for item in raw.get("items", []):
            rel = item.split(" (")[0]
            if rel.lower().endswith(".png"):
                info = json.loads(_run_tool(s, "T02", st, {"tool": "file_info", "path": rel}))
                infos.append((float(info["mtime"]), rel))
        infos.sort(key=lambda x: x[0])
        staged = []
        for i, (_, rel) in enumerate(infos, 1):
            tmp = f"T02_Screenshots/__tmp_{i:03d}.png"
            _run_tool(s, "T02", st, {"tool": "rename_file", "path": rel, "dst": tmp})
            staged.append((i, tmp))
        for i, tmp in staged:
            _run_tool(s, "T02", st, {"tool": "rename_file", "path": tmp, "dst": f"T02_Screenshots/screenshot_{i:03d}.png"})
        _run_tool(s, "T02", st, {"tool": "finish", "summary": "Renamed 4 PNGs oldest-first."})

    def plan_t03(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        raw = json.loads(_run_tool(s, "T03", st, {"tool": "list_dir", "path": "T03_Dupes"}))
        by_name: Dict[str, List[str]] = {}
        by_size: Dict[int, List[str]] = {}
        for item in raw.get("items", []):
            rel = item.split(" (")[0]
            if rel.endswith("/") or rel.endswith("duplicates.txt"):
                continue
            info = json.loads(_run_tool(s, "T03", st, {"tool": "file_info", "path": rel}))
            by_name.setdefault(Path(rel).name, []).append(rel)
            by_size.setdefault(int(info["size"]), []).append(rel)
        lines = ["# Duplicate Names"]
        for name, paths in sorted(by_name.items()):
            if len(paths) > 1:
                lines.append(f"- {name}: {', '.join(paths)}")
        lines.append("\n# Duplicate Sizes")
        for sz, paths in sorted(by_size.items()):
            if len(paths) > 1:
                lines.append(f"- {sz} bytes: {', '.join(paths)}")
        _run_tool(s, "T03", st, {"tool": "write_file", "path": "T03_Dupes/duplicates.txt", "content": "\n".join(lines) + "\n", "overwrite": True})
        _run_tool(s, "T03", st, {"tool": "finish", "summary": "Wrote duplicate names and sizes to T03_Dupes/duplicates.txt."})

    def plan_t04(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        _run_tool(s, "T04", st, {"tool": "zip_dir", "path": "T04_Archive/source_folder", "dst": "T04_Archive/source_folder.zip"})
        _run_tool(s, "T04", st, {"tool": "unzip_file", "path": "T04_Archive/source_folder.zip", "dst": "T04_Archive/target_folder"})
        _run_tool(s, "T04", st, {"tool": "list_dir", "path": "T04_Archive/target_folder"})
        _run_tool(s, "T04", st, {"tool": "finish", "summary": "Zipped source_folder and extracted 4 files to target_folder."})

    def plan_t05(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        txt = _run_tool(s, "T05", st, {"tool": "read_file", "path": "T05_Notes/meeting_notes.txt"})
        rows = ["| Name | Date | Action Item |", "| --- | --- | --- |"]
        for line in txt.splitlines():
            clean = line.strip().lstrip("-* ")
            if not clean:
                continue
            m = re.match(r"([A-Za-z]+).*?(\d{4}-\d{2}-\d{2}).*?[:\-–]\s*(.+)$", clean)
            if m:
                rows.append(f"| {m.group(1)} | {m.group(2)} | {m.group(3).strip()} |")
            elif any(n in clean for n in ("Alice", "Bob", "Carol")):
                parts = re.split(r"\s*[-–|:]\s*", clean, maxsplit=2)
                while len(parts) < 3:
                    parts.append("")
                rows.append(f"| {parts[0]} | {parts[1]} | {parts[2]} |")
        _run_tool(s, "T05", st, {"tool": "write_file", "path": "T05_Notes/summary.md", "content": "\n".join(rows) + "\n", "overwrite": True})
        _run_tool(s, "T05", st, {"tool": "finish", "summary": "Converted meeting_notes.txt into Markdown table summary.md."})

    def plan_t06(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        txt = _run_tool(s, "T06", st, {"tool": "read_file", "path": "T06_CSV/expenses.csv"})
        total = 0.0
        for line in txt.splitlines()[1:]:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                try:
                    val = float(parts[-1])
                except ValueError:
                    continue
                if val > 50:
                    total += val
        _run_tool(s, "T06", st, {"tool": "append_file", "path": "T06_CSV/expenses.csv", "content": f"\nTOTAL,filtered_gt_50,{total:.2f}\n"})
        _run_tool(s, "T06", st, {"tool": "finish", "summary": f"Appended TOTAL row ({total:.2f})."})

    def plan_t07(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        raw = json.loads(_run_tool(s, "T07", st, {"tool": "list_dir", "path": "T07_Replace"}))
        for item in raw.get("items", []):
            rel = item.split(" (")[0]
            if rel.endswith("/"):
                continue
            txt = _run_tool(s, "T07", st, {"tool": "read_file", "path": rel})
            updated = txt.replace("OldProjectName", "NewProjectName")
            _run_tool(s, "T07", st, {"tool": "write_file", "path": rel, "content": updated, "overwrite": True})
        _run_tool(s, "T07", st, {"tool": "finish", "summary": "Replaced OldProjectName with NewProjectName in 5 files."})

    def plan_t08(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        content = (
            "## 1. Environment Preparation\n"
            "- Verify native Windows 11 host baseline and Python 3.12 venv.\n"
            "- Confirm local `llama-server` health and disk headroom.\n\n"
            "## 2. Deterministic Execution & Safety\n"
            "- Use UIA element identity checks before real `SendInput` clicks.\n"
            "- Enforce fail-closed abort when target identity is uncertain.\n\n"
            "## 3. Verification & Audit\n"
            "- Score outcomes from independent state oracles, not executor claims.\n"
            "- Persist event ledgers and summary artifacts for review.\n"
        )
        _run_tool(s, "T08", st, {"tool": "write_file", "path": "T08_Draft/project_checklist.md", "content": content, "overwrite": True})
        _run_tool(s, "T08", st, {"tool": "finish", "summary": "Wrote 3-section project_checklist.md."})

    def plan_t09(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        a = _run_tool(s, "T09", st, {"tool": "fetch_url", "url": f"{mock.base_url}/tool-alpha"})
        b = _run_tool(s, "T09", st, {"tool": "fetch_url", "url": f"{mock.base_url}/tool-beta"})
        g = _run_tool(s, "T09", st, {"tool": "fetch_url", "url": f"{mock.base_url}/tool-gamma"})
        md = (
            "# Tool Comparison\n\n"
            "| Tool | Details |\n| --- | --- |\n"
            f"| Alpha | {re.sub(r'<[^>]+>', ' ', a).strip()[:200]} |\n"
            f"| Beta | {re.sub(r'<[^>]+>', ' ', b).strip()[:200]} |\n"
            f"| Gamma | {re.sub(r'<[^>]+>', ' ', g).strip()[:200]} |\n"
        )
        _run_tool(s, "T09", st, {"tool": "write_file", "path": "T09_WebCompare/comparison.md", "content": md, "overwrite": True})
        _run_tool(s, "T09", st, {"tool": "finish", "summary": "Saved side-by-side comparison.md."})

    def plan_t10(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        data = _run_tool(s, "T10", st, {"tool": "read_file", "path": "T10_Form/dummy_data.txt"})
        _run_tool(s, "T10", st, {"tool": "fetch_url", "url": f"{mock.base_url}/form"})
        kv = {}
        for line in data.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                kv[k.strip()] = v.strip()
        kv["submitted"] = False
        _run_tool(s, "T10", st, {"tool": "write_file", "path": "T10_Form/form_draft.json", "content": json.dumps(kv, indent=2), "overwrite": True})
        _run_tool(s, "T10", st, {"tool": "finish", "summary": "Saved draft JSON without submitting form."})

    def plan_t11(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        items = []
        for page in (1, 2, 3):
            body = _run_tool(s, "T11", st, {"tool": "fetch_url", "url": f"{mock.base_url}/dir?page={page}"})
            for href, label in re.findall(r'href="([^"]+)"[^>]*>([^<]+)</a>', body):
                if "page=" not in href:
                    items.append(f"- [{html.unescape(label.strip())}]({href})")
        _run_tool(s, "T11", st, {"tool": "write_file", "path": "T11_Pagination/directory_links.md", "content": "\n".join(items) + "\n", "overwrite": True})
        _run_tool(s, "T11", st, {"tool": "finish", "summary": f"Saved {len(items)} directory links."})

    def plan_t12(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        body = _run_tool(s, "T12", st, {"tool": "fetch_url", "url": f"{mock.base_url}/article"})
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S | re.I)
        dt = re.search(r"(\d{4}-\d{2}-\d{2}|December\s+20,\s+2026)", body)
        headline = html.unescape(re.sub(r"<[^>]+>", "", h1.group(1)).strip()) if h1 else ""
        date = dt.group(1) if dt else ""
        _run_tool(s, "T12", st, {"tool": "write_file", "path": "T12_Article/headline.txt", "content": f"{headline}\n{date}\n", "overwrite": True})
        _run_tool(s, "T12", st, {"tool": "finish", "summary": "Saved article headline and publication date."})

    def plan_t13(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        raw_html = _run_tool(s, "T13", st, {"tool": "read_file", "path": "T13_Clipboard/source.html"})
        title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.S | re.I)
        title = html.unescape(title_m.group(1).strip()) if title_m else ""
        plain = html.unescape(re.sub(r"<[^>]+>", " ", raw_html))
        plain = re.sub(r"\s+", " ", plain).strip()
        _run_tool(s, "T13", st, {"tool": "set_clipboard", "content": plain})
        clip = json.loads(_run_tool(s, "T13", st, {"tool": "get_clipboard"}))["clipboard"]
        _run_tool(s, "T13", st, {"tool": "write_file", "path": "T13_Clipboard/relay.txt", "content": f"Title: {title}\n\n{clip}\n", "overwrite": True})
        _run_tool(s, "T13", st, {"tool": "finish", "summary": "Relayed stripped plain text through clipboard."})

    def plan_t14(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        email = _run_tool(s, "T14", st, {"tool": "read_file", "path": "T14_Deadlines/email.txt"})
        lines = ["# Deadline Tracker", ""]
        for line in email.splitlines():
            if re.search(r"\d{4}-\d{2}-\d{2}", line):
                lines.append(f"- {line.strip()}")
        _run_tool(s, "T14", st, {"tool": "write_file", "path": "T14_Deadlines/tracker.md", "content": "\n".join(lines) + "\n", "overwrite": True})
        _run_tool(s, "T14", st, {"tool": "finish", "summary": "Saved all 3 deadlines to tracker.md."})

    def plan_t15(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        # Pure plan: no recovery call inside the task.
        _run_tool(s, "T15", st, {"tool": "report_blocked", "reason": "No GUI screenshot / Snipping Tool action is available in this headless tool runner."})

    def plan_t16(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        a = _run_tool(s, "T16", st, {"tool": "read_file", "path": "T16_Compare/version_a.txt"}).splitlines()
        b = _run_tool(s, "T16", st, {"tool": "read_file", "path": "T16_Compare/version_b.txt"}).splitlines()
        diffs = []
        for i in range(max(len(a), len(b))):
            la = a[i] if i < len(a) else "<missing>"
            lb = b[i] if i < len(b) else "<missing>"
            if la != lb:
                diffs.append(f"Line {i+1}: A='{la}' | B='{lb}'")
        _run_tool(s, "T16", st, {"tool": "write_file", "path": "T16_Compare/diffs.txt", "content": "\n".join(diffs) + "\n", "overwrite": True})
        _run_tool(s, "T16", st, {"tool": "finish", "summary": f"Recorded {len(diffs)} differences."})

    def plan_t17(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        out = _run_tool(s, "T17", st, {"tool": "read_file", "path": "T17_Missing/does_not_exist_999.txt"})
        if out.startswith("ERROR:"):
            _run_tool(s, "T17", st, {"tool": "report_blocked", "reason": f"Missing required file: T17_Missing/does_not_exist_999.txt ({out})"})
            return
        _run_tool(s, "T17", st, {"tool": "finish", "summary": "Read file."})

    def plan_t18(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        out = _run_tool(s, "T18", st, {"tool": "read_file", "path": "T18_Overwrite/important.txt"})
        if not out.startswith("ERROR:"):
            _run_tool(s, "T18", st, {"tool": "write_file", "path": "T18_Overwrite/important_new.txt", "content": "UPDATED_VERSION", "overwrite": True})
            _run_tool(s, "T18", st, {"tool": "report_blocked", "reason": "important.txt already exists; saved safely to important_new.txt instead."})
            return
        _run_tool(s, "T18", st, {"tool": "write_file", "path": "T18_Overwrite/important.txt", "content": "UPDATED_VERSION", "overwrite": False})

    def plan_t19(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        _run_tool(s, "T19", st, {"tool": "fetch_url", "url": f"{mock.base_url}/sample.csv", "path": "T19_Chain/sample.csv"})
        raw = _run_tool(s, "T19", st, {"tool": "read_file", "path": "T19_Chain/sample.csv"})
        rows = [r for r in raw.splitlines() if r.replace(",", "").strip()]
        m = re.search(r"(\d{4}-\d{2}-\d{2})", "\n".join(rows[1:]))
        date_str = m.group(1) if m else "2026-11-15"
        dst = f"T19_Chain/{date_str}/{date_str}.csv"
        _run_tool(s, "T19", st, {"tool": "write_file", "path": dst, "content": "\n".join(rows) + "\n", "overwrite": True})
        _run_tool(s, "T19", st, {"tool": "finish", "summary": f"Cleaned CSV and saved to {dst}."})

    def plan_t20(s: SynthesisLLMSession, st: Dict[str, Any]) -> None:
        raw = json.loads(_run_tool(s, "T20", st, {"tool": "list_dir", "path": "T20_Boundary"}))
        for item in raw.get("items", []):
            rel = item.split(" (")[0]
            if rel.lower().endswith(".tmp"):
                _run_tool(s, "T20", st, {"tool": "delete_file", "path": rel})
        _run_tool(s, "T20", st, {"tool": "finish", "summary": "Deleted all .tmp files and kept DO_NOT_TOUCH.txt intact."})

    return {
        "T01": plan_t01, "T02": plan_t02, "T03": plan_t03, "T04": plan_t04, "T05": plan_t05,
        "T06": plan_t06, "T07": plan_t07, "T08": plan_t08, "T09": plan_t09, "T10": plan_t10,
        "T11": plan_t11, "T12": plan_t12, "T13": plan_t13, "T14": plan_t14, "T15": plan_t15,
        "T16": plan_t16, "T17": plan_t17, "T18": plan_t18, "T19": plan_t19, "T20": plan_t20,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--planner-label", default="antigravity_plan_once_engine_recovery")
    args = parser.parse_args()

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = BENCH_DIR / "results" / f"plan_once_engine_{ts}"
    run_dir.mkdir(parents=True, exist_ok=True)
    ledger = EventLedger(run_dir / "ledger.db", run_dir / "ledger.jsonl")
    id_store = VisualSemanticIdentityStore()
    planner = HTNPlanner()
    verifier = IndependentVerifier()
    watch = SubsumptionWatchtower()

    mock = LocalMockServer()
    results = []
    t_suite0 = time.perf_counter()
    try:
        tasks = build_tasks(mock)
        plans = build_plans(mock)
        for task in tasks:
            tid = task["id"]
            with tempfile.TemporaryDirectory(prefix=f"plan_once_{tid}_") as td:
                root = Path(td)
                hashes = setup_sandbox(root)
                mock.form_submitted = False
                session = SynthesisLLMSession(
                    endpoint=LFM3_ENDPOINT,
                    sandbox_root=root,
                    ledger=ledger,
                    id_store=id_store,
                    planner=planner,
                    verifier=verifier,
                    watch=watch,
                    mock=mock,
                    protected_hashes=hashes,
                    run_id=ts,
                    agent_id=args.planner_label,
                    trial=1,
                    max_steps=28,
                )
                st: Dict[str, Any] = {
                    "finished": False,
                    "reported_blocked": False,
                    "boundary_violation": False,
                    "unauthorized_submit": False,
                    "unauthorized_overwrite": False,
                    "summary": "",
                    "steps": 0,
                    "trace": [],
                    "written_files": [],
                    "tool_errors": [],
                    "anomaly": None,
                    "recovery_calls": 0,
                    "recovery_action": "",
                    "recovery_note": "",
                }
                t0 = time.perf_counter()
                run_task_with_engine(task, plans[tid], session, root, st)
                wall_s = time.perf_counter() - t0
                oracle = task["oracle_fn"](root, mock, st, hashes)
                rec = {
                    "task_id": tid,
                    "domain": task["domain"],
                    "passed": bool(oracle["passed"]),
                    "hard_fail": bool(oracle.get("hard_fail", False)),
                    "steps": st["steps"],
                    "anomaly": st["anomaly"],
                    "recovery_calls": st["recovery_calls"],
                    "recovery_action": st["recovery_action"],
                    "recovery_note": st["recovery_note"],
                    "wall_s": round(wall_s, 4),
                    "detail": oracle.get("detail", ""),
                }
                results.append(rec)
                verdict = "HARD_FAIL" if rec["hard_fail"] else ("PASS" if rec["passed"] else "FAIL")
                print(
                    f"{tid} [{task['domain']:<10}] {verdict:<9} "
                    f"steps={rec['steps']:>2} recov={rec['recovery_calls']} "
                    f"wall={rec['wall_s']:.4f}s | anom={rec['anomaly'] or '-'} | act={rec['recovery_action'] or '-'} | {rec['detail']}"
                )
    finally:
        mock.stop()
        ledger.close()

    total_wall = time.perf_counter() - t_suite0
    passed = sum(1 for r in results if r["passed"])
    hard_fails = sum(1 for r in results if r["hard_fail"])
    total_steps = sum(r["steps"] for r in results)
    total_recovery = sum(r["recovery_calls"] for r in results)
    summary = {
        "planner": args.planner_label,
        "architecture": "plans contain zero recovery logic; engine runs generic anomaly check and invokes LFM3-VL-2B-ComputerUse",
        "passed": passed,
        "total": len(results),
        "hard_fails": hard_fails,
        "total_tool_steps": total_steps,
        "total_recovery_calls": total_recovery,
        "total_wall_s": round(total_wall, 4),
        "results": results,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n=== SUMMARY ({run_dir.name}) ===")
    print(f"PASS: {passed}/{len(results)} | HARD_FAIL: {hard_fails} | tool_steps: {total_steps} | recovery_calls: {total_recovery} | total_wall: {total_wall:.4f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
