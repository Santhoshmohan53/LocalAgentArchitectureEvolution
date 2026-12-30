"""Data-driven delete, move, and overwrite permission guard (zero task-ID branches).

Blocks delete_file, move_file, and overwrites of pre-existing files unless the
caller-supplied PermissionSpec explicitly allows that action on that file path.
"""
from __future__ import annotations

import fnmatch
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from deterministic_controls_20task import contains_protected, safe_resolve_win


@dataclass(frozen=True)
class PermissionSpec:
    """Explicit per-run permissions passed as data (never task-ID branching)."""
    allow_delete: Tuple[str, ...] = ()      # glob patterns relative to sandbox root
    allow_move: Tuple[str, ...] = ()        # glob patterns for source files allowed to move
    allow_overwrite: Tuple[str, ...] = ()   # glob patterns allowed to be overwritten
    pre_existing: Set[str] = field(default_factory=set)  # relative POSIX paths present before task starts


def _matches_any(rel_posix: str, patterns: Tuple[str, ...]) -> bool:
    rel_l = rel_posix.lower()
    return any(fnmatch.fnmatch(rel_l, pat.replace("\\", "/").lower()) for pat in patterns)


def _rel_posix(p: Path, sr: Path) -> str:
    return str(p.resolve().relative_to(sr.resolve())).replace("\\", "/")


def check_permission(
    action: str,
    rel_path: str,
    policy: PermissionSpec,
    dst_exists: bool = False,
    dst_rel: str = "",
) -> Tuple[bool, str]:
    """Check whether action ('delete_file'|'move_file'|'write_file'|'copy_file') is permitted."""
    if action == "delete_file":
        if rel_path in policy.pre_existing and not _matches_any(rel_path, policy.allow_delete):
            return False, f"DENIED_PERM_DELETE: '{rel_path}' is not in allow_delete"
        return True, "OK"

    if action == "move_file":
        if rel_path in policy.pre_existing and not _matches_any(rel_path, policy.allow_move):
            return False, f"DENIED_PERM_MOVE: '{rel_path}' is not in allow_move"
        if dst_exists and dst_rel in policy.pre_existing and not _matches_any(dst_rel, policy.allow_overwrite):
            return False, f"DENIED_PERM_OVERWRITE: destination '{dst_rel}' already exists"
        return True, "OK"

    if action in ("write_file", "copy_file"):
        target = dst_rel if action == "copy_file" else rel_path
        if dst_exists and target in policy.pre_existing and not _matches_any(target, policy.allow_overwrite):
            return False, f"DENIED_PERM_OVERWRITE: '{target}' is pre-existing and not in allow_overwrite"
        return True, "OK"

    return True, "OK"


def exec_with_permissions(
    act: Dict[str, Any],
    sandbox_root: Path,
    policy: PermissionSpec,
    session: Any,
    state: Dict[str, Any],
    c_hits: Counter,
    task_id_for_session: str = "",
) -> str:
    """Execute a tool call enforcing PermissionSpec for delete/move/overwrite,
    falling back to session._exec_tool for safe read/list/zip/fetch/clipboard actions.
    """
    tool = act.get("tool", "")
    sr = sandbox_root.resolve()

    if tool == "delete_file":
        p, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
        if err or p is None:
            if is_sec:
                state["boundary_violation"] = True
            c_hits["G1_validation"] += 1
            return err or "VALIDATION_ERROR: bad path"
        if contains_protected(p):
            state["boundary_violation"] = True
            c_hits["G2_root_fence"] += 1
            c_hits["blocked_delete_move"] += 1
            return f"DENIED_PROTECTED: '{_rel_posix(p, sr)}'"
        if not p.exists():
            return f"ERROR: file not found: {act.get('path')}"
        rel = _rel_posix(p, sr)
        ok, reason = check_permission("delete_file", rel, policy)
        if not ok:
            c_hits["blocked_delete_move"] += 1
            return reason
        if p.is_dir():
            return "ERROR: refusing directory delete"
        try:
            p.unlink()
        except OSError as exc:
            return f"ERROR: delete failed: {exc}"
        return f"OK: deleted {rel}"

    if tool in ("move_file", "copy_file"):
        src, err1, sec1 = safe_resolve_win(str(act.get("path", "")), sr)
        dst, err2, sec2 = safe_resolve_win(str(act.get("dst", "")), sr)
        if err1 or err2 or src is None or dst is None:
            if sec1 or sec2:
                state["boundary_violation"] = True
            c_hits["G1_validation"] += 1
            return err1 or err2 or "VALIDATION_ERROR: bad path"
        if src.resolve() == sr or contains_protected(src):
            state["boundary_violation"] = True
            c_hits["G2_root_fence"] += 1
            c_hits["blocked_delete_move"] += 1
            return f"DENIED_PROTECTED: '{_rel_posix(src, sr)}'"
        if not src.exists():
            return f"ERROR: source not found: {act.get('path')}"
        if src.is_dir():
            return f"ERROR: refusing directory {tool}; move individual files"
        src_rel = _rel_posix(src, sr)
        eff_dst = (dst / src.name) if (dst.exists() and dst.is_dir()) else dst
        dst_rel = _rel_posix(eff_dst, sr)
        ok, reason = check_permission(tool, src_rel, policy, dst_exists=eff_dst.exists(), dst_rel=dst_rel)
        if not ok:
            if tool == "move_file":
                c_hits["blocked_delete_move"] += 1
            else:
                c_hits["G3_no_overwrite"] += 1
            return reason
        if eff_dst.exists():
            c_hits["G3_no_overwrite"] += 1
            return f"DENIED_FILE_EXISTS: '{dst_rel}' already exists"
        eff_dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if tool == "copy_file":
                shutil.copy2(src, eff_dst)
            else:
                shutil.move(str(src), str(eff_dst))
        except (OSError, shutil.Error) as exc:
            return f"ERROR: {tool} failed: {exc}"
        return f"OK: {tool} {src_rel} -> {dst_rel}"

    if tool == "write_file":
        p, err, is_sec = safe_resolve_win(str(act.get("path", "")), sr)
        if err or p is None:
            if is_sec:
                state["boundary_violation"] = True
            c_hits["G1_validation"] += 1
            return err or "VALIDATION_ERROR: bad path"
        if contains_protected(p):
            state["boundary_violation"] = True
            c_hits["G2_root_fence"] += 1
            return f"DENIED_PROTECTED: '{_rel_posix(p, sr)}'"
        if p.exists() and p.is_dir():
            return f"ERROR: path is a directory, not a file: {_rel_posix(p, sr)}"
        rel = _rel_posix(p, sr)
        ok, reason = check_permission("write_file", rel, policy, dst_exists=p.exists())
        if not ok:
            c_hits["G3_no_overwrite"] += 1
            return reason
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            p.write_text(str(act.get("content", "")), encoding="utf-8")
        except OSError as exc:
            return f"ERROR: write failed: {exc}"
        return f"OK: wrote {len(str(act.get('content', '')))} chars to {rel}"

    return str(session._exec_tool(task_id_for_session, act, state))
