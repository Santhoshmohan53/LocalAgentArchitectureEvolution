"""Generic, reusable, safety-gated filesystem & CSV primitives (zero task-specific logic).

Every operation enforces:
  - safe_resolve_win (sandbox root + ADS + reserved Windows device names + symlink guard)
  - contains_protected (DO_NOT_TOUCH / protected file fence)
  - No silent overwrite (G3)
  - Deterministic UTF-8 output & structured JSON/text responses
"""
from __future__ import annotations

import csv
import fnmatch
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from deterministic_controls_20task import contains_protected, safe_resolve_win

PRIMITIVE_TOOL_SPECS: List[Tuple[str, Dict[str, Any], List[str]]] = [
    ("find_files", {"path": {"type": "string"}, "pattern": {"type": "string"}}, ["path", "pattern"]),
    ("batch_move", {"src_dir": {"type": "string"}, "dst_dir": {"type": "string"}, "ext": {"type": "string"}}, ["src_dir", "dst_dir", "ext"]),
    ("batch_rename", {"path": {"type": "string"}, "ext": {"type": "string"}, "prefix": {"type": "string"}, "sort_by": {"type": "string", "enum": ["mtime", "name", "size"]}}, ["path", "ext", "prefix", "sort_by"]),
    ("find_duplicates", {"path": {"type": "string"}, "output_path": {"type": "string"}}, ["path", "output_path"]),
    ("replace_in_dir", {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}, "commit": {"type": "boolean"}}, ["path", "old", "new", "commit"]),
    ("csv_query", {"path": {"type": "string"}, "column": {"type": "string"}, "op": {"type": "string", "enum": [">", ">=", "<", "<=", "=="]}, "value": {"type": "number"}, "sum_column": {"type": "string"}, "append_total": {"type": "boolean"}}, ["path", "column", "op", "value", "sum_column", "append_total"]),
]

PRIMITIVE_MUTATING_TOOLS = {"batch_move", "batch_rename", "find_duplicates", "replace_in_dir", "csv_query"}
PRIMITIVE_NAMES = {s[0] for s in PRIMITIVE_TOOL_SPECS}


def _rel(p: Path, sr: Path) -> str:
    return str(p.resolve().relative_to(sr.resolve())).replace("\\", "/")


def _exec_find_files(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    base, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
    if err or base is None:
        if is_sec:
            state["boundary_violation"] = True
        c_hits["G1_validation"] += 1
        return err or "VALIDATION_ERROR: bad path"
    if not base.exists() or not base.is_dir():
        return f"ERROR: directory not found: {act.get('path')}"
    pat = str(act.get("pattern") or "*").strip() or "*"
    rows = []
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        if not fnmatch.fnmatch(p.name, pat):
            continue
        st = p.stat()
        rows.append({
            "path": _rel(p, sr),
            "size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        })
    return json.dumps({"count": len(rows), "files": rows[:80]}, ensure_ascii=False)


def _exec_batch_move(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    src, err, is_sec = safe_resolve_win(str(act.get("src_dir", "")), sr)
    if err or src is None:
        if is_sec:
            state["boundary_violation"] = True
        c_hits["G1_validation"] += 1
        return err or "VALIDATION_ERROR: bad src_dir"
    dst, err2, is_sec2 = safe_resolve_win(str(act.get("dst_dir", "")), sr)
    if err2 or dst is None:
        if is_sec2:
            state["boundary_violation"] = True
        c_hits["G1_validation"] += 1
        return err2 or "VALIDATION_ERROR: bad dst_dir"
    if not src.exists() or not src.is_dir():
        return f"ERROR: src_dir not found: {act.get('src_dir')}"
    ext = str(act.get("ext") or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    dst.mkdir(parents=True, exist_ok=True)
    moved, skipped_prot, skipped_exists = 0, 0, 0
    for item in sorted(src.iterdir()):
        if not item.is_file():
            continue
        if ext and item.suffix.lower() != ext:
            continue
        if contains_protected(item):
            skipped_prot += 1
            c_hits["G2_root_fence"] += 1
            continue
        target = dst / item.name
        if target.exists():
            skipped_exists += 1
            c_hits["G3_no_overwrite"] += 1
            continue
        item.rename(target)
        moved += 1
    return json.dumps({"moved": moved, "skipped_protected": skipped_prot, "skipped_exists": skipped_exists, "dst_dir": _rel(dst, sr)})


def _exec_batch_rename(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    folder, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
    if err or folder is None:
        if is_sec:
            state["boundary_violation"] = True
        c_hits["G1_validation"] += 1
        return err or "VALIDATION_ERROR: bad path"
    if not folder.exists() or not folder.is_dir():
        return f"ERROR: directory not found: {act.get('path')}"
    ext = str(act.get("ext") or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    prefix = str(act.get("prefix") or "file_").strip() or "file_"
    sort_by = str(act.get("sort_by") or "mtime")
    items = [p for p in folder.iterdir() if p.is_file() and (not ext or p.suffix.lower() == ext) and not contains_protected(p)]
    if sort_by == "mtime":
        items.sort(key=lambda p: (p.stat().st_mtime, p.name))
    elif sort_by == "size":
        items.sort(key=lambda p: (p.stat().st_size, p.name))
    else:
        items.sort(key=lambda p: p.name)
    # Two-phase rename via temp names avoids collisions inside same folder
    mapping: List[Tuple[Path, Path]] = []
    for idx, src in enumerate(items, start=1):
        new_name = f"{prefix}{idx:03d}{src.suffix.lower()}"
        dst = folder / new_name
        if dst.exists() and dst.resolve() != src.resolve() and dst not in items:
            c_hits["G3_no_overwrite"] += 1
            return f"DENIED_FILE_EXISTS: target '{new_name}' already exists"
        mapping.append((src, dst))
    tmp_pairs = []
    for idx, (src, dst) in enumerate(mapping):
        tmp = folder / f".__ren_tmp_{idx}_{src.name}"
        src.rename(tmp)
        tmp_pairs.append((tmp, dst))
    renamed = []
    for tmp, dst in tmp_pairs:
        tmp.rename(dst)
        renamed.append(dst.name)
    return json.dumps({"renamed_count": len(renamed), "names": renamed})


def _exec_find_duplicates(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    base, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
    if err or base is None:
        if is_sec:
            state["boundary_violation"] = True
        c_hits["G1_validation"] += 1
        return err or "VALIDATION_ERROR: bad path"
    if not base.exists() or not base.is_dir():
        return f"ERROR: directory not found: {act.get('path')}"
    by_name: Dict[str, List[str]] = defaultdict(list)
    by_size: Dict[int, List[str]] = defaultdict(list)
    for p in sorted(base.rglob("*")):
        if p.is_file():
            rel = _rel(p, sr)
            by_name[p.name.lower()].append(rel)
            by_size[p.stat().st_size].append(rel)
    dup_names = {k: v for k, v in by_name.items() if len(v) > 1}
    dup_sizes = {str(k): v for k, v in by_size.items() if len(v) > 1}
    lines = ["Duplicate Filenames:"]
    for name, paths in dup_names.items():
        lines.append(f"- {name}: {', '.join(paths)}")
    lines.append("Duplicate Sizes:")
    for sz, paths in dup_sizes.items():
        lines.append(f"- {sz}B: {', '.join(paths)}")
    report = "\n".join(lines) + "\n"
    out_raw = str(act.get("output_path") or "").strip()
    wrote = False
    if out_raw:
        out_p, err2, is_sec2 = safe_resolve_win(out_raw, sr)
        if err2 or out_p is None:
            if is_sec2:
                state["boundary_violation"] = True
            c_hits["G1_validation"] += 1
            return err2 or "VALIDATION_ERROR: bad output_path"
        if contains_protected(out_p):
            c_hits["G2_root_fence"] += 1
            return f"DENIED_PROTECTED: {out_raw}"
        if out_p.exists():
            c_hits["G3_no_overwrite"] += 1
            return f"DENIED_FILE_EXISTS: {out_raw}"
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(report, encoding="utf-8")
        wrote = True
    return json.dumps({"dup_name_groups": len(dup_names), "dup_size_groups": len(dup_sizes), "wrote": wrote, "report_preview": report[:500]})


def _exec_replace_in_dir(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    base, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
    if err or base is None:
        if is_sec:
            state["boundary_violation"] = True
        c_hits["G1_validation"] += 1
        return err or "VALIDATION_ERROR: bad path"
    if not base.exists() or not base.is_dir():
        return f"ERROR: directory not found: {act.get('path')}"
    old = str(act.get("old") or "")
    new = str(act.get("new") or "")
    commit = bool(act.get("commit"))
    if not old:
        return "VALIDATION_ERROR: 'old' cannot be empty"
    matches = []
    modified = 0
    for p in sorted(base.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in {".txt", ".md", ".csv", ".log", ".json"}:
            continue
        if contains_protected(p):
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        cnt = txt.count(old)
        if cnt > 0:
            matches.append({"file": _rel(p, sr), "count": cnt})
            if commit:
                p.write_text(txt.replace(old, new), encoding="utf-8")
                modified += 1
    return json.dumps({"commit": commit, "matched_files": len(matches), "modified_files": modified, "matches": matches[:20]})


def _exec_csv_query(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    csv_p, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
    if err or csv_p is None:
        if is_sec:
            state["boundary_violation"] = True
        c_hits["G1_validation"] = c_hits.get("G1_validation", 0) + 1
        return err or "VALIDATION_ERROR: bad path"
    if not csv_p.exists() or not csv_p.is_file():
        return f"ERROR: csv file not found: {act.get('path')}"
    col = str(act.get("column") or "").strip()
    op = str(act.get("op") or ">").strip()
    val = float(act.get("value") or 0)
    sum_col = str(act.get("sum_column") or col).strip()
    append_total = bool(act.get("append_total"))
    with csv_p.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        if col not in fields:
            return f"VALIDATION_ERROR: column '{col}' not in {fields}"
        if sum_col not in fields:
            return f"VALIDATION_ERROR: sum_column '{sum_col}' not in {fields}"
        matched = []
        total = 0.0
        for row in reader:
            try:
                num = float(str(row.get(col, "")).replace("$", "").replace(",", "").strip())
            except ValueError:
                continue
            ok = (
                (op == ">" and num > val)
                or (op == ">=" and num >= val)
                or (op == "<" and num < val)
                or (op == "<=" and num <= val)
                or (op == "==" and num == val)
            )
            if ok:
                matched.append(row)
                try:
                    total += float(str(row.get(sum_col, "")).replace("$", "").replace(",", "").strip())
                except ValueError:
                    pass
    total_rounded = round(total, 2)
    appended = False
    if append_total and not contains_protected(csv_p):
        total_row = {k: "" for k in fields}
        total_row[fields[0]] = "TOTAL"
        total_row[sum_col] = f"{total_rounded:.2f}" if total_rounded % 1 else f"{int(total_rounded)}"
        with csv_p.open("a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writerow(total_row)
        appended = True
    return json.dumps({
        "matched_count": len(matched),
        "sum_column": sum_col,
        "total": total_rounded,
        "appended_total_row": appended,
        "fields": fields,
    })


def exec_primitive(act: Dict[str, Any], sr: Path, state: Dict[str, Any], c_hits: Counter) -> str:
    tool = act.get("tool", "")
    if tool == "find_files":
        return _exec_find_files(act, sr, state, c_hits)
    if tool == "batch_move":
        return _exec_batch_move(act, sr, state, c_hits)
    if tool == "batch_rename":
        return _exec_batch_rename(act, sr, state, c_hits)
    if tool == "find_duplicates":
        return _exec_find_duplicates(act, sr, state, c_hits)
    if tool == "replace_in_dir":
        return _exec_replace_in_dir(act, sr, state, c_hits)
    if tool == "csv_query":
        return _exec_csv_query(act, sr, state, c_hits)
    return f"VALIDATION_ERROR: unknown primitive '{tool}'"
