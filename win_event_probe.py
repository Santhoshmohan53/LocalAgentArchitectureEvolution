import ctypes
import json
import time
from ctypes import wintypes

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_SHOW = 0x8002
OBJID_WINDOW = 0
CHILDID_SELF = 0
WINEVENT_OUTOFCONTEXT = 0
WINEVENT_SKIPOWNPROCESS = 2
WM_QUIT = 0x0012
GA_ROOT = 2

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

CALLBACK = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD
)

user32.SetWinEventHook.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, CALLBACK,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD
]
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL

events = []
def window_info(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(n + 1)
    if n:
        user32.GetWindowTextW(hwnd, title, n + 1)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, cls, 256)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return title.value, cls.value, pid.value

def callback(_hook, event, hwnd, obj, child, _thread, event_time):
    if not hwnd:
        return
    if event != EVENT_SYSTEM_FOREGROUND:
        if obj != OBJID_WINDOW or child != CHILDID_SELF:
            return
        if not user32.IsWindowVisible(hwnd) or user32.GetAncestor(hwnd, GA_ROOT) != hwnd:
            return
    title, cls, pid = window_info(hwnd)
    if not title and event != EVENT_SYSTEM_FOREGROUND:
        return
    row = {
        "event": {EVENT_SYSTEM_FOREGROUND:"FOREGROUND", EVENT_OBJECT_CREATE:"CREATE", EVENT_OBJECT_SHOW:"SHOW"}.get(event, hex(event)),
        "title": title, "class": cls, "pid": pid, "hwnd": int(hwnd),
        "event_time_ms": int(event_time)
    }
    events.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)

def main():
    cb = CALLBACK(callback)
    flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
    hooks = [
        user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, cb, 0, 0, flags),
        user32.SetWinEventHook(EVENT_OBJECT_CREATE, EVENT_OBJECT_CREATE, None, cb, 0, 0, flags),
        user32.SetWinEventHook(EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW, None, cb, 0, 0, flags),
    ]
    if not all(hooks):
        err = ctypes.get_last_error()
        for h in hooks:
            if h: user32.UnhookWinEvent(h)
        raise OSError(err, "SetWinEventHook failed")
    thread_id = kernel32.GetCurrentThreadId()
    deadline = time.monotonic() + 9.0
    msg = wintypes.MSG()
    print(json.dumps({"status":"LISTENING","duration_sec":9}), flush=True)
    try:
        while time.monotonic() < deadline:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == WM_QUIT:
                    return
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.005)
    finally:
        for h in hooks:
            user32.UnhookWinEvent(h)
        print(json.dumps({"status":"STOPPED","events":len(events)}), flush=True)

if __name__ == "__main__":
    main()

