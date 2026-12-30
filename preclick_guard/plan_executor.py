"""Plan-once, execute-locally runner with tiered LLM fallback.

Design (zero LLM-per-tool-call loop):
  1. Primary path (0 LLM calls):
     Execute a deterministic list of steps directly in Python using
     `observe()` + `GuardExecutor.click(target, guard=True)`.
  2. Fallback path A — text-only plan-once (1 LLM call for N steps):
     Only when no deterministic plan is given (or explicitly requested),
     send structured UI element metadata + goal to a local OpenAI-compatible
     `llama-server` endpoint (no `--mmproj` needed) to obtain the full JSON
     step list in ONE round-trip, then execute every step locally in Python.
  3. Fallback path B — visual grounding (1 shot, only on UIA lookup failure):
     Only when `observe()` cannot resolve an element AND a visual endpoint
     is configured, send one window capture to `LFM3-VL-2B-ComputerUse` to
     predict normalized (0..1000) coordinates, validate window ownership
     via the safety fence, and never bounce back to the LLM per step.

Fail-closed:
  - Unknown actions, malformed plans, or guard aborts halt execution
    immediately instead of guessing or looping back to the model.
  - Existing v1 guard_executor.py remains pure (no LLM code or imports).
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import json
import struct
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request

from guard_executor import GuardExecutor, TargetSnapshot, ensure_dpi_aware, observe

ALLOWED_ACTIONS = {"click", "wait", "verify_enabled"}


@dataclass
class StepResult:
    index: int
    action: str
    automation_id: str
    status: str  # "ok" | "aborted:<reason>"
    executor_claim: str = ""
    source: str = "deterministic"  # "deterministic" | "text_plan" | "visual_fallback"
    guard_to_sendinput_ms: Optional[float] = None
    elapsed_ms: float = 0.0


@dataclass
class PlanRunResult:
    completed: bool
    llm_calls: int
    visual_calls: int
    stopped_reason: str = ""
    steps: List[StepResult] = field(default_factory=list)
    total_elapsed_ms: float = 0.0


def parse_plan_json(raw_text: str) -> List[Dict[str, Any]]:
    """Strictly parse and validate a JSON step list returned by a planner model."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()

    data = json.loads(text)
    if isinstance(data, dict) and "steps" in data:
        steps = data["steps"]
    elif isinstance(data, list):
        steps = data
    else:
        raise ValueError("plan must be a JSON array or an object with a 'steps' array")

    if not isinstance(steps, list) or not steps:
        raise ValueError("plan 'steps' must be a non-empty list")

    validated: List[Dict[str, Any]] = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"step[{i}] must be an object")
        action = str(step.get("action", "")).strip()
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"step[{i}] has unsupported action {action!r}")
        if action in ("click", "verify_enabled"):
            aid = str(step.get("automation_id", "")).strip()
            if not aid:
                raise ValueError(f"step[{i}] action {action!r} requires 'automation_id'")
            validated.append({"action": action, "automation_id": aid})
        elif action == "wait":
            ms = int(step.get("ms", 0))
            if ms < 0 or ms > 5000:
                raise ValueError(f"step[{i}] wait ms out of bounds [0, 5000]: {ms}")
            validated.append({"action": "wait", "ms": ms})
    return validated


def request_text_plan(
    goal: str,
    elements: List[Dict[str, Any]],
    endpoint_url: str = "http://127.0.0.1:8765/v1/chat/completions",
    model: str = "LFM3-VL-2B-ComputerUse",
    timeout_s: float = 60.0,
) -> List[Dict[str, Any]]:
    """Single text-only call (no image, no mmproj required) returning all steps."""
    sys_prompt = (
        "Return ONLY valid JSON: {\"steps\": [{\"action\": \"click\", \"automation_id\": \"...\"}]}. "
        f"Allowed actions: {sorted(ALLOWED_ACTIONS)}. "
        "Do not output prose or markdown."
    )
    user_payload = json.dumps({"goal": goal, "elements": elements}, ensure_ascii=True)
    body = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 256,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_payload},
        ],
    }
    req = urllib.request.Request(
        endpoint_url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = str(data["choices"][0]["message"].get("content", "") or "")
    return parse_plan_json(content)


def _capture_window_bmp(hwnd: int) -> Tuple[bytes, Tuple[int, int, int, int]]:
    """Capture a window rectangle as an in-memory 24-bit BMP via Win32 GDI."""
    wr = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr))
    w, ht = wr.right - wr.left, wr.bottom - wr.top
    if w <= 0 or ht <= 0:
        raise RuntimeError(f"invalid window dimensions for hwnd={hwnd}: {w}x{ht}")

    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32
    hdc_src = user32.GetWindowDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_src)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_src, w, ht)
    gdi32.SelectObject(hdc_mem, hbmp)
    gdi32.BitBlt(hdc_mem, 0, 0, w, ht, hdc_src, wr.left, wr.top, 0x00CC0020)

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    bih = _BITMAPINFOHEADER()
    bih.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bih.biWidth = w
    bih.biHeight = -ht
    bih.biPlanes = 1
    bih.biBitCount = 24
    bih.biCompression = 0
    row_bytes = ((w * 3 + 3) // 4) * 4
    img_size = row_bytes * ht
    buf = ctypes.create_string_buffer(img_size)
    gdi32.GetDIBits(hdc_mem, hbmp, 0, ht, buf, ctypes.byref(bih), 0)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(0, hdc_src)

    header = struct.pack("<2sIHHI", b"BM", 14 + 40 + img_size, 0, 0, 14 + 40)
    return header + bytes(bih) + buf.raw, (wr.left, wr.top, wr.right, wr.bottom)


def request_visual_point(
    hwnd: int,
    description: str,
    endpoint_url: str = "http://127.0.0.1:8765/v1/chat/completions",
    model: str = "LFM3-VL-2B-ComputerUse",
    timeout_s: float = 120.0,
) -> Optional[Tuple[int, int]]:
    """One-shot visual fallback: returns screen pixel (x, y) or None on uncertainty."""
    bmp_bytes, wr = _capture_window_bmp(hwnd)
    win_w, win_h = wr[2] - wr[0], wr[3] - wr[1]
    b64 = base64.b64encode(bmp_bytes).decode("ascii")

    body = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 256,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "click",
                    "description": "Click on the screen at normalized coordinates (0..1000).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "integer"},
                            "y": {"type": "integer"},
                        },
                        "required": ["x", "y"],
                    },
                },
            }
        ],
        "messages": [
            {
                "role": "system",
                "content": (
                    "Use normalized 0..1000 coordinates and call the click tool "
                    "for the requested UI element."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/bmp;base64,{b64}"}},
                    {"type": "text", "text": f"Click the element: {description}"},
                ],
            },
        ],
    }
    req = urllib.request.Request(
        endpoint_url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    msg = data["choices"][0]["message"]
    tcs = msg.get("tool_calls") or []
    if not tcs:
        return None
    fn = tcs[0].get("function") or {}
    if fn.get("name") != "click":
        return None
    args = json.loads(fn.get("arguments") or "{}")
    nx, ny = args.get("x"), args.get("y")
    if not isinstance(nx, int) or not isinstance(ny, int):
        return None
    if not (0 <= nx <= 1000 and 0 <= ny <= 1000):
        return None
    px = wr[0] + int(round(nx * win_w / 1000.0))
    py = wr[1] + int(round(ny * win_h / 1000.0))
    return (px, py)


def execute_plan(
    hwnd: int,
    fence_pid: int,
    steps: Optional[List[Dict[str, Any]]] = None,
    goal: Optional[str] = None,
    elements: Optional[List[Dict[str, Any]]] = None,
    text_plan_url: Optional[str] = None,
    visual_fallback_url: Optional[str] = None,
    model: str = "LFM3-VL-2B-ComputerUse",
    guard: bool = True,
) -> PlanRunResult:
    """Execute a full plan locally in Python with at most 1 planning LLM call."""
    ensure_dpi_aware()
    t_total0 = time.perf_counter_ns()
    llm_calls = 0
    visual_calls = 0
    source = "deterministic"

    # 1. Obtain plan: deterministic first, text-only plan-once fallback second.
    if steps is None:
        if not (goal and text_plan_url):
            return PlanRunResult(
                completed=False,
                llm_calls=0,
                visual_calls=0,
                stopped_reason="no_plan_and_no_text_fallback",
                total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
            )
        llm_calls += 1
        source = "text_plan"
        try:
            steps = request_text_plan(
                goal=goal,
                elements=elements or [],
                endpoint_url=text_plan_url,
                model=model,
            )
        except Exception as exc:
            return PlanRunResult(
                completed=False,
                llm_calls=llm_calls,
                visual_calls=0,
                stopped_reason=f"plan_error:{type(exc).__name__}",
                total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
            )

    executor = GuardExecutor(fence_pid=fence_pid)
    results: List[StepResult] = []

    # 2. Execute every step purely in local Python (zero LLM calls between steps).
    for idx, step in enumerate(steps):
        t0 = time.perf_counter_ns()
        action = str(step.get("action", "")).strip()

        if action == "wait":
            ms = int(step.get("ms", 0))
            if 0 < ms <= 5000:
                time.sleep(ms / 1000.0)
            results.append(
                StepResult(
                    index=idx,
                    action=action,
                    automation_id="",
                    status="ok",
                    source=source,
                    elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                )
            )
            continue

        aid = str(step.get("automation_id", "")).strip()
        if action == "verify_enabled":
            try:
                snap = observe(hwnd, aid)
                ok = bool(snap.automation_id)
                st = "ok" if ok else "aborted:not_found"
            except Exception as exc:
                st = f"aborted:error:{type(exc).__name__}"
            results.append(
                StepResult(
                    index=idx,
                    action=action,
                    automation_id=aid,
                    status=st,
                    source=source,
                    elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                )
            )
            if st != "ok":
                return PlanRunResult(
                    completed=False,
                    llm_calls=llm_calls,
                    visual_calls=visual_calls,
                    stopped_reason=st,
                    steps=results,
                    total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
                )
            continue

        if action == "click":
            step_source = source
            try:
                target: TargetSnapshot = observe(hwnd, aid)
            except Exception:
                # Cold visual fallback ONLY when UIA cannot resolve the target.
                if not visual_fallback_url:
                    st = "aborted:element_not_found"
                    results.append(
                        StepResult(
                            index=idx,
                            action=action,
                            automation_id=aid,
                            status=st,
                            source=step_source,
                            elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                        )
                    )
                    return PlanRunResult(
                        completed=False,
                        llm_calls=llm_calls,
                        visual_calls=visual_calls,
                        stopped_reason=st,
                        steps=results,
                        total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
                    )
                visual_calls += 1
                step_source = "visual_fallback"
                try:
                    pt = request_visual_point(
                        hwnd=hwnd,
                        description=aid,
                        endpoint_url=visual_fallback_url,
                        model=model,
                    )
                except Exception as exc:
                    st = f"aborted:visual_error:{type(exc).__name__}"
                    results.append(
                        StepResult(
                            index=idx,
                            action=action,
                            automation_id=aid,
                            status=st,
                            source=step_source,
                            elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                        )
                    )
                    return PlanRunResult(
                        completed=False,
                        llm_calls=llm_calls,
                        visual_calls=visual_calls,
                        stopped_reason=st,
                        steps=results,
                        total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
                    )
                if pt is None:
                    st = "aborted:visual_uncertain"
                    results.append(
                        StepResult(
                            index=idx,
                            action=action,
                            automation_id=aid,
                            status=st,
                            source=step_source,
                            elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                        )
                    )
                    return PlanRunResult(
                        completed=False,
                        llm_calls=llm_calls,
                        visual_calls=visual_calls,
                        stopped_reason=st,
                        steps=results,
                        total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
                    )
                # Visual fallback returns only a coordinate; fail-closed without
                # positive UIA element identity under GuardExecutor.
                st = "aborted:visual_unverified_identity"
                results.append(
                    StepResult(
                        index=idx,
                        action=action,
                        automation_id=aid,
                        status=st,
                        executor_claim=f"visual_point:{pt[0]},{pt[1]}",
                        source=step_source,
                        elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                    )
                )
                return PlanRunResult(
                    completed=False,
                    llm_calls=llm_calls,
                    visual_calls=visual_calls,
                    stopped_reason=st,
                    steps=results,
                    total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
                )

            claim = executor.click(target, guard=guard)
            meta = executor.last_meta
            st = "ok" if claim == "sent" else claim
            results.append(
                StepResult(
                    index=idx,
                    action=action,
                    automation_id=aid,
                    status=st,
                    executor_claim=claim,
                    source=step_source,
                    guard_to_sendinput_ms=meta.guard_to_sendinput_ms,
                    elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
                )
            )
            if st != "ok":
                return PlanRunResult(
                    completed=False,
                    llm_calls=llm_calls,
                    visual_calls=visual_calls,
                    stopped_reason=st,
                    steps=results,
                    total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
                )
            continue

        st = f"aborted:unsupported_action:{action}"
        results.append(
            StepResult(
                index=idx,
                action=action,
                automation_id=aid,
                status=st,
                source=source,
                elapsed_ms=(time.perf_counter_ns() - t0) / 1_000_000.0,
            )
        )
        return PlanRunResult(
            completed=False,
            llm_calls=llm_calls,
            visual_calls=visual_calls,
            stopped_reason=st,
            steps=results,
            total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
        )

    return PlanRunResult(
        completed=True,
        llm_calls=llm_calls,
        visual_calls=visual_calls,
        stopped_reason="",
        steps=results,
        total_elapsed_ms=(time.perf_counter_ns() - t_total0) / 1_000_000.0,
    )
