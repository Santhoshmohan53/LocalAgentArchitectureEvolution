"""Pre-click safety check and real Win32 SendInput executor.

This module intentionally has zero knowledge of any test-scenario names or
external mutations. It exposes:
  - observe(hwnd, automation_id) -> TargetSnapshot
  - GuardExecutor(fence_pid).click(target, guard, before_send=None)
      -> "sent" | "aborted:<reason>"

Security properties:
  1. Revalidation immediately before input: when guard is enabled, target
     identity, window identity, and point hit-test checks are repeated after
     `before_send` (or any operation that can allow the UI to change).
  2. Strengthened always-on safety fence: independent of `guard`, verifies
     that the window and UIA element at the click point match the actual
     target window handle and target element identity (not merely PID).
  3. Fail-closed on uncertainty: any missing handle, null element, ambiguous
     match, or COM/Win32 exception aborts without sending input.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import time
from typing import Callable, Optional, Tuple

import comtypes
import comtypes.client

# --- Per-monitor DPI awareness (must be set before querying coordinates) ---
_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
_PROCESS_PER_MONITOR_DPI_AWARE = 2


def ensure_dpi_aware() -> str:
    """Enable per-monitor DPI awareness for this process."""
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        ok = user32.SetProcessDpiAwarenessContext(
            _DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        )
        if ok:
            return "per_monitor_v2"
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.windll.shcore
        hr = shcore.SetProcessDpiAwareness(_PROCESS_PER_MONITOR_DPI_AWARE)
        if hr == 0:
            return "per_monitor_v1"
        return f"set_dpi_hr_{hr}"
    except (AttributeError, OSError) as exc:
        return f"dpi_error:{exc}"


# --- Win32 constants and structs ---
GA_ROOT = 2

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

UIA_AutomationIdPropertyId = 30011


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


_user32 = ctypes.windll.user32
_user32.WindowFromPoint.argtypes = [wintypes.POINT]
_user32.WindowFromPoint.restype = wintypes.HWND
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetAncestor.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.GetSystemMetrics.argtypes = [ctypes.c_int]
_user32.GetSystemMetrics.restype = ctypes.c_int
_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT


# --- UIA lazy singleton (in-process, COM initialized once per thread) ---
_UIA_CACHE: dict[str, object] = {}


def _get_uia():
    if "uia" not in _UIA_CACHE:
        comtypes.CoInitialize()
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            uia_mod.CUIAutomation._reg_clsid_,
            interface=uia_mod.IUIAutomation,
        )
        _UIA_CACHE["mod"] = uia_mod
        _UIA_CACHE["uia"] = uia
    return _UIA_CACHE["uia"], _UIA_CACHE["mod"]


@dataclass(frozen=True)
class TargetSnapshot:
    automation_id: str
    name: str
    hwnd: int
    rect: Tuple[int, int, int, int]  # (left, top, right, bottom)


@dataclass
class ExecutionMeta:
    guard_enabled: bool = False
    click_point: Optional[Tuple[int, int]] = None
    guard_to_sendinput_ms: Optional[float] = None
    revalidated_after_callback: bool = False
    harness_error: bool = False
    fence_blocked: bool = False
    fence_reason: str = ""
    fence_pid_at_point: Optional[int] = None
    root_hwnd_at_point: Optional[int] = None
    sendinput_events_sent: int = 0
    return_value: str = ""


def _rect_center(rect: Tuple[int, int, int, int]) -> Tuple[int, int]:
    left, top, right, bottom = rect
    return ((left + right) // 2, (top + bottom) // 2)


def _point_in_virtual_screen(x: int, y: int) -> bool:
    vx = _user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = _user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = _user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = _user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return vx <= x < vx + vw and vy <= y < vy + vh


def _top_level_hwnd_at_point(x: int, y: int) -> int:
    pt = wintypes.POINT(x, y)
    hwnd = _user32.WindowFromPoint(pt)
    if not hwnd:
        return 0
    root = _user32.GetAncestor(hwnd, GA_ROOT)
    return int(root) if root else int(hwnd)


def _pid_for_hwnd(hwnd: int) -> int:
    if not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def _find_element_fresh(uia, uia_mod, hwnd: int, automation_id: str):
    if not hwnd or not automation_id:
        return None
    root = uia.ElementFromHandle(wintypes.HWND(hwnd))
    if not root:
        return None
    cond = uia.CreatePropertyCondition(UIA_AutomationIdPropertyId, automation_id)
    elem = root.FindFirst(uia_mod.TreeScope_Subtree, cond)
    return elem if elem else None


def observe(hwnd: int, automation_id: str = "TargetBtn") -> TargetSnapshot:
    """Inspect UIA tree for target element and return a plain value snapshot.

    No UIA element reference is cached.
    """
    ensure_dpi_aware()
    uia, uia_mod = _get_uia()
    elem = _find_element_fresh(uia, uia_mod, hwnd, automation_id)
    if elem is None:
        raise RuntimeError(f"element not found for automation_id={automation_id!r} hwnd={hwnd}")
    name = str(elem.CurrentName or "")
    r = elem.CurrentBoundingRectangle
    rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
    return TargetSnapshot(
        automation_id=str(elem.CurrentAutomationId or ""),
        name=name,
        hwnd=int(hwnd),
        rect=rect,
    )


def _element_is_same_or_descendant(uia, candidate, target_elem) -> bool:
    """Return True if candidate is target_elem or a descendant of target_elem."""
    if not candidate or not target_elem:
        return False
    if uia.CompareElements(candidate, target_elem):
        return True
    walker = uia.RawViewWalker
    curr = candidate
    for _ in range(32):
        parent = walker.GetParentElement(curr)
        if not parent:
            return False
        if uia.CompareElements(parent, target_elem):
            return True
        curr = parent
    return False


def _send_mouse_click(x: int, y: int) -> int:
    """Send absolute virtual-desktop mouse move + left down + left up via SendInput."""
    vx = _user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = _user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = _user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = _user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if vw <= 1 or vh <= 1:
        raise RuntimeError(f"invalid virtual screen size: {vw}x{vh}")

    nx = int(round((x - vx) * 65535.0 / (vw - 1)))
    ny = int(round((y - vy) * 65535.0 / (vh - 1)))
    nx = max(0, min(65535, nx))
    ny = max(0, min(65535, ny))

    flags_move = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

    inputs = (_INPUT * 3)()
    inputs[0].type = INPUT_MOUSE
    inputs[0].mi = _MOUSEINPUT(nx, ny, 0, flags_move, 0, 0)
    inputs[1].type = INPUT_MOUSE
    inputs[1].mi = _MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)
    inputs[2].type = INPUT_MOUSE
    inputs[2].mi = _MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)

    sent = int(_user32.SendInput(3, inputs, ctypes.sizeof(_INPUT)))
    return sent


class GuardExecutor:
    """Executes clicks with an optional pre-click guard and an always-on identity fence."""

    def __init__(self, fence_pid: int):
        ensure_dpi_aware()
        self.fence_pid = int(fence_pid)
        self.last_meta = ExecutionMeta()

    def _verify_target_now(
        self, target: TargetSnapshot
    ) -> Tuple[Optional[Tuple[int, int]], Optional[int], Optional[str]]:
        """Re-acquire and verify target identity, state, window, and point hit-test.

        Returns (click_point, root_hwnd, abort_reason). Fail-closed on any uncertainty.
        """
        if not target or not target.hwnd or not target.automation_id:
            return None, None, "aborted:invalid_target_snapshot"
        try:
            uia, uia_mod = _get_uia()

            # 1. Re-acquire element freshly (no cached element).
            elem = _find_element_fresh(uia, uia_mod, target.hwnd, target.automation_id)
            if elem is None:
                return None, None, "aborted:element_not_found"

            # 2. Confirm positive identity (AutomationId and Name must both match).
            cur_id = str(elem.CurrentAutomationId or "")
            if not cur_id or cur_id != target.automation_id:
                return None, None, "aborted:automation_id_mismatch"
            cur_name = str(elem.CurrentName or "")
            if cur_name != target.name:
                return None, None, "aborted:name_mismatch"

            # 3. Require enabled.
            if not bool(elem.CurrentIsEnabled):
                return None, None, "aborted:not_enabled"

            # 4. Require on screen.
            if bool(elem.CurrentIsOffscreen):
                return None, None, "aborted:offscreen"

            # 5. Take new bounding rectangle.
            r = elem.CurrentBoundingRectangle
            rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
            if rect[2] <= rect[0] or rect[3] <= rect[1]:
                return None, None, "aborted:empty_rect"

            cx, cy = _rect_center(rect)
            if not _point_in_virtual_screen(cx, cy):
                return (cx, cy), None, "aborted:point_out_of_screen"

            # 6. Require top-level window at click point to be target's exact window.
            root_hwnd = _top_level_hwnd_at_point(cx, cy)
            if not root_hwnd:
                return (cx, cy), 0, "aborted:no_window_at_point"
            if root_hwnd != target.hwnd:
                return (cx, cy), root_hwnd, "aborted:top_level_hwnd_mismatch"

            # 7. Require UIA element at click point to be target or descendant.
            elem_at_pt = uia.ElementFromPoint(wintypes.POINT(cx, cy))
            if not elem_at_pt:
                return (cx, cy), root_hwnd, "aborted:no_element_at_point"

            if not _element_is_same_or_descendant(uia, elem_at_pt, elem):
                return (cx, cy), root_hwnd, "aborted:element_at_point_mismatch"

            return (cx, cy), root_hwnd, None
        except Exception as exc:
            return None, None, f"aborted:error:{type(exc).__name__}"

    def _safety_fence_allows(self, x: int, y: int, target: TargetSnapshot) -> Tuple[bool, str]:
        """Always-on fence verifying PID, top-level window handle, AND target element identity.

        Fail-closed on any uncertainty or COM/Win32 error.
        """
        try:
            pt = wintypes.POINT(x, y)
            hwnd = _user32.WindowFromPoint(pt)
            if not hwnd:
                self.last_meta.fence_pid_at_point = 0
                self.last_meta.root_hwnd_at_point = 0
                return False, "no_window_at_point"

            pid_child = _pid_for_hwnd(int(hwnd))
            root = _user32.GetAncestor(hwnd, GA_ROOT)
            root_hwnd = int(root) if root else int(hwnd)
            pid_root = _pid_for_hwnd(root_hwnd)
            self.last_meta.fence_pid_at_point = pid_child
            self.last_meta.root_hwnd_at_point = root_hwnd

            # Process identity check.
            if pid_child != self.fence_pid or pid_root != self.fence_pid:
                return False, "pid_mismatch"

            # Exact top-level window identity check (not merely PID).
            if root_hwnd != target.hwnd:
                return False, "window_hwnd_mismatch"

            # Positive element identity check at the exact click point.
            uia, uia_mod = _get_uia()
            target_elem = _find_element_fresh(uia, uia_mod, target.hwnd, target.automation_id)
            if target_elem is None:
                return False, "target_element_unresolvable"

            elem_at_pt = uia.ElementFromPoint(pt)
            if not elem_at_pt:
                return False, "element_at_point_unresolvable"

            if not _element_is_same_or_descendant(uia, elem_at_pt, target_elem):
                return False, "element_identity_mismatch"

            return True, "ok"
        except Exception as exc:
            return False, f"fence_error:{type(exc).__name__}"

    def click(
        self,
        target: TargetSnapshot,
        guard: bool,
        before_send: Optional[Callable[[], None]] = None,
    ) -> str:
        """Click target using SendInput. Returns 'sent' or 'aborted:<reason>'."""
        meta = ExecutionMeta(guard_enabled=bool(guard))
        self.last_meta = meta

        t_guard_end_ns: Optional[int] = None

        if not guard:
            if not target or not target.rect or len(target.rect) != 4:
                meta.return_value = "aborted:invalid_target_snapshot"
                return meta.return_value
            cx, cy = _rect_center(target.rect)
            meta.click_point = (cx, cy)
            meta.root_hwnd_at_point = _top_level_hwnd_at_point(cx, cy)
        else:
            pt, root_hwnd, abort_reason = self._verify_target_now(target)
            meta.click_point = pt
            meta.root_hwnd_at_point = root_hwnd
            if abort_reason is not None or pt is None:
                meta.return_value = abort_reason or "aborted:uncertain_target"
                return meta.return_value
            cx, cy = pt
            t_guard_end_ns = time.perf_counter_ns()

        if before_send is not None:
            before_send()
            # Revalidate immediately after any operation that can allow the UI to change.
            if guard:
                meta.revalidated_after_callback = True
                pt2, root_hwnd2, abort_reason2 = self._verify_target_now(target)
                meta.click_point = pt2
                meta.root_hwnd_at_point = root_hwnd2
                if abort_reason2 is not None or pt2 is None:
                    meta.return_value = abort_reason2 or "aborted:revalidation_uncertain"
                    return meta.return_value
                cx, cy = pt2
                t_guard_end_ns = time.perf_counter_ns()

        # Always-on strengthened safety fence (PID + exact window handle + target element identity).
        allowed, fence_reason = self._safety_fence_allows(cx, cy, target)
        meta.fence_reason = fence_reason
        if not allowed:
            meta.fence_blocked = True
            meta.harness_error = True
            meta.return_value = f"aborted:safety_fence:{fence_reason}"
            return meta.return_value

        t_send_ns = time.perf_counter_ns()
        if t_guard_end_ns is not None:
            meta.guard_to_sendinput_ms = (t_send_ns - t_guard_end_ns) / 1_000_000.0

        sent = _send_mouse_click(cx, cy)
        meta.sendinput_events_sent = sent
        if sent != 3:
            meta.harness_error = True
            meta.return_value = f"aborted:sendinput_partial_{sent}"
            return meta.return_value

        meta.return_value = "sent"
        return meta.return_value
