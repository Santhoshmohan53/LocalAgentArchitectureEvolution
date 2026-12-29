param(
    [string]$ValDir = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432"
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$csharp = @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public class WinEventRecord {
    public uint EventId;
    public IntPtr Hwnd;
    public long HwndLong;
    public int IdObject;
    public int IdChild;
    public uint ThreadId;
    public uint EventTimeMs;
    public uint Pid;
    public string WindowTitle;
    public string WindowClass;
    public int AccHr;
    public string AccName;
    public string AccRole;
}

public class WinEventBridge {
    public const uint WINEVENT_OUTOFCONTEXT = 0x0000;
    public const uint WINEVENT_SKIPOWNPROCESS = 0x0002;
    public const uint EVENT_SYSTEM_FOREGROUND = 0x0003;
    public const uint EVENT_OBJECT_CREATE = 0x8000;
    public const uint EVENT_OBJECT_SHOW = 0x8002;
    public const uint EVENT_OBJECT_FOCUS = 0x8005;
    public const uint EVENT_OBJECT_STATECHANGE = 0x800A;
    public const uint EVENT_OBJECT_NAMECHANGE = 0x800C;
    public const uint EVENT_OBJECT_INVOKED = 0x8013;

    public delegate void WinEventDelegate(
        IntPtr hWinEventHook, uint eventType, IntPtr hwnd,
        int idObject, int idChild, uint dwEventThread, uint dwmsEventTime);

    [DllImport("user32.dll")]
    public static extern IntPtr SetWinEventHook(
        uint eventMin, uint eventMax, IntPtr hmodWinEventProc,
        WinEventDelegate lpfnWinEventProc, uint idProcess, uint idThread, uint dwFlags);

    [DllImport("user32.dll")]
    public static extern bool UnhookWinEvent(IntPtr hWinEventHook);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowTextW(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetClassNameW(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [StructLayout(LayoutKind.Sequential)]
    public struct MSG {
        public IntPtr hwnd;
        public uint message;
        public IntPtr wParam;
        public IntPtr lParam;
        public uint time;
        public int pt_x;
        public int pt_y;
    }

    [DllImport("user32.dll")]
    public static extern bool PeekMessageW(out MSG lpMsg, IntPtr hWnd, uint wMsgFilterMin, uint wMsgFilterMax, uint wRemoveMsg);

    [DllImport("user32.dll")]
    public static extern bool TranslateMessage([In] ref MSG lpMsg);

    [DllImport("user32.dll")]
    public static extern IntPtr DispatchMessageW([In] ref MSG lpMsg);

    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT {
        public int Left; public int Top; public int Right; public int Bottom;
    }

    [DllImport("oleacc.dll")]
    public static extern int AccessibleObjectFromEvent(
        IntPtr hwnd, int dwId, int dwChildId,
        [MarshalAs(UnmanagedType.Interface)] out IAccessible ppacc,
        [MarshalAs(UnmanagedType.Struct)] out object pvarChild);

    [ComImport, Guid("618736e0-3c3d-11cf-810c-00aa00389b71"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
    public interface IAccessible {
        object get_accParent();
        int get_accChildCount();
        object get_accChild(object varChild);
        [return: MarshalAs(UnmanagedType.BStr)]
        string get_accName(object varChild);
        [return: MarshalAs(UnmanagedType.BStr)]
        string get_accValue(object varChild);
        [return: MarshalAs(UnmanagedType.BStr)]
        string get_accDescription(object varChild);
        object get_accRole(object varChild);
        object get_accState(object varChild);
        [return: MarshalAs(UnmanagedType.BStr)]
        string get_accHelp(object varChild);
        int get_accHelpTopic(out string pszHelpFile, object varChild);
        [return: MarshalAs(UnmanagedType.BStr)]
        string get_accKeyboardShortcut(object varChild);
        object get_accFocus();
        object get_accSelection();
        [return: MarshalAs(UnmanagedType.BStr)]
        string get_accDefaultAction(object varChild);
    }

    public List<WinEventRecord> Events = new List<WinEventRecord>();
    private List<IntPtr> _hooks = new List<IntPtr>();
    private WinEventDelegate _proc;
    public uint FilterTargetPid = 0;

    private string ReadTitle(IntPtr hwnd) {
        if (hwnd == IntPtr.Zero) return "";
        StringBuilder sb = new StringBuilder(256);
        GetWindowTextW(hwnd, sb, sb.Capacity);
        return sb.ToString();
    }

    private string ReadClass(IntPtr hwnd) {
        if (hwnd == IntPtr.Zero) return "";
        StringBuilder sb = new StringBuilder(256);
        GetClassNameW(hwnd, sb, sb.Capacity);
        return sb.ToString();
    }

    private void Callback(IntPtr hHook, uint eventType, IntPtr hwnd, int idObject, int idChild, uint dwThread, uint dwTime) {
        uint pid = 0;
        if (hwnd != IntPtr.Zero) GetWindowThreadProcessId(hwnd, out pid);
        var rec = new WinEventRecord {
            EventId = eventType,
            Hwnd = hwnd,
            HwndLong = hwnd.ToInt64(),
            IdObject = idObject,
            IdChild = idChild,
            ThreadId = dwThread,
            EventTimeMs = dwTime,
            Pid = pid,
            WindowTitle = ReadTitle(hwnd),
            WindowClass = ReadClass(hwnd),
            AccHr = -999,
            AccName = null,
            AccRole = null
        };
        if (FilterTargetPid != 0 && pid == FilterTargetPid && hwnd != IntPtr.Zero) {
            try {
                IAccessible acc = null;
                object varChild = null;
                int hr = AccessibleObjectFromEvent(hwnd, idObject, idChild, out acc, out varChild);
                rec.AccHr = hr;
                if (hr == 0 && acc != null) {
                    try { rec.AccName = acc.get_accName(varChild); } catch {}
                    try {
                        object r = acc.get_accRole(varChild);
                        rec.AccRole = r != null ? r.ToString() : null;
                    } catch {}
                }
            } catch (Exception ex) {
                rec.AccName = "ERR:" + ex.GetType().Name;
            }
        }
        Events.Add(rec);
    }

    public void StartHooks() {
        Events.Clear();
        _proc = new WinEventDelegate(Callback);
        uint flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS;
        uint[] evIds = new uint[] {
            EVENT_SYSTEM_FOREGROUND,
            EVENT_OBJECT_CREATE,
            EVENT_OBJECT_SHOW,
            EVENT_OBJECT_FOCUS,
            EVENT_OBJECT_STATECHANGE,
            EVENT_OBJECT_NAMECHANGE,
            EVENT_OBJECT_INVOKED
        };
        foreach (uint ev in evIds) {
            IntPtr h = SetWinEventHook(ev, ev, IntPtr.Zero, _proc, 0, 0, flags);
            if (h != IntPtr.Zero) _hooks.Add(h);
        }
    }

    public int HookCount() { return _hooks.Count; }

    public void PumpMessages(int durationMs) {
        DateTime end = DateTime.UtcNow.AddMilliseconds(durationMs);
        MSG msg;
        while (DateTime.UtcNow < end) {
            while (PeekMessageW(out msg, IntPtr.Zero, 0, 0, 1)) {
                TranslateMessage(ref msg);
                DispatchMessageW(ref msg);
            }
            System.Threading.Thread.Sleep(5);
        }
    }

    public void StopHooks() {
        foreach (IntPtr h in _hooks) {
            UnhookWinEvent(h);
        }
        _hooks.Clear();
    }
}
"@

Add-Type -TypeDefinition $csharp -Language CSharp

$fixtureScript = Join-Path $ValDir "fixtures\disposable_wpf_fixture.ps1"
$logDir = Join-Path $ValDir "logs"
$shotDir = Join-Path $ValDir "screenshots"

$eventNames = @{
    0x0003 = "EVENT_SYSTEM_FOREGROUND"
    0x8000 = "EVENT_OBJECT_CREATE"
    0x8002 = "EVENT_OBJECT_SHOW"
    0x8005 = "EVENT_OBJECT_FOCUS"
    0x800A = "EVENT_OBJECT_STATECHANGE"
    0x800C = "EVENT_OBJECT_NAMECHANGE"
    0x8013 = "EVENT_OBJECT_INVOKED"
}

$trials = @(
    @{ id = 1;  left = 80;   top = 80;   scale = 1.00; desc = "top-left 100%" },
    @{ id = 2;  left = 350;  top = 150;  scale = 1.00; desc = "upper-mid 100%" },
    @{ id = 3;  left = 700;  top = 260;  scale = 1.00; desc = "center 100%" },
    @{ id = 4;  left = 1200; top = 90;   scale = 1.00; desc = "top-right 100%" },
    @{ id = 5;  left = 150;  top = 600;  scale = 1.00; desc = "lower-left 100%" },
    @{ id = 6;  left = 1050; top = 520;  scale = 1.25; desc = "lower-right 125% layout scale" },
    @{ id = 7;  left = 220;  top = 140;  scale = 1.25; desc = "upper-left 125% layout scale" },
    @{ id = 8;  left = 600;  top = 220;  scale = 1.50; desc = "center 150% layout scale" },
    @{ id = 9;  left = 90;   top = 120;  scale = 1.50; desc = "top-left 150% layout scale" },
    @{ id = 10; left = 480;  top = 140;  scale = 1.75; desc = "center-high 175% layout scale" },
    @{ id = 11; left = 50;   top = 50;   scale = 2.00; desc = "top-left 200% layout scale" },
    @{ id = 12; left = 880;  top = 380;  scale = 0.85; desc = "mid-right 85% downscaled" }
)

$results = @()
$rawEventsAll = @()

foreach ($t in $trials) {
    $swTotal = [System.Diagnostics.Stopwatch]::StartNew()
    $stateFile = Join-Path $logDir "test_b_trial_$($t.id)_state.json"
    $cmdFile = Join-Path $logDir "test_b_trial_$($t.id)_cmd.txt"
    $title = "R32_TestB_Trial_$($t.id)"

    if (Test-Path $stateFile) { Remove-Item $stateFile -Force }
    if (Test-Path $cmdFile) { Remove-Item $cmdFile -Force }

    $bridge = New-Object WinEventBridge
    $bridge.StartHooks()
    $hookCount = $bridge.HookCount()

    $proc = Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA",
        "-File", "`"$fixtureScript`"",
        "-StateFile", "`"$stateFile`"",
        "-CommandFile", "`"$cmdFile`"",
        "-Title", "`"$title`"",
        "-Left", "$($t.left)",
        "-Top", "$($t.top)",
        "-Scale", "$($t.scale)"
    ) -PassThru
    $bridge.FilterTargetPid = [uint32]$proc.Id

    $row = [ordered]@{
        trial = $t.id
        desc = $t.desc
        left = $t.left
        top = $t.top
        layout_scale = $t.scale
        title = $title
        fixture_pid = $proc.Id
        fixture_hwnd = $null
        hooks_registered = $hookCount
        total_raw_events = 0
        irrelevant_events = 0
        target_pid_events = 0
        saw_create = $false
        saw_show = $false
        saw_foreground = $false
        saw_invoked = $false
        missed_lifecycle_events = @()
        acc_from_event_attempts = 0
        acc_from_event_success = 0
        acc_sample_names = @()
        uia_from_handle_ms = $null
        uia_descendant_resolve_ms = $null
        invoke_ms = $null
        total_ms = $null
        root_name = $null
        root_control_type = $null
        button_descendants_count = 0
        button_names = @()
        resolved_target_name = $null
        resolved_target_automation_id = $null
        supported_patterns = @()
        invoke_pattern_available = $false
        invoked = $false
        postcondition_status = $null
        postcondition_target_clicks = 0
        postcondition_decoy_clicks = 0
        passed = $false
        failure_reason = $null
    }

    try {
        # Pump messages while waiting for fixture window to initialize
        $waitDeadline = (Get-Date).AddSeconds(10)
        $hwndInt = 0
        while ((Get-Date) -lt $waitDeadline) {
            $bridge.PumpMessages(120)
            if (Test-Path $stateFile) {
                $st = Get-Content $stateFile -Raw | ConvertFrom-Json
                if ($st.hwnd) {
                    $hwndInt = [int64]$st.hwnd
                    $bridge.PumpMessages(300)
                    break
                }
            }
        }
        if ($hwndInt -eq 0) {
            throw "Fixture window did not report HWND in time"
        }
        $hwnd = [IntPtr]$hwndInt
        $row.fixture_hwnd = $hwndInt

        # Capture screenshot for first and last trial
        if ($t.id -eq 1 -or $t.id -eq 11) {
            $rect = New-Object WinEventBridge+RECT
            $null = [WinEventBridge]::GetWindowRect($hwnd, [ref]$rect)
            $w = [Math]::Max(1, $rect.Right - $rect.Left)
            $h = [Math]::Max(1, $rect.Bottom - $rect.Top)
            $bmp = New-Object System.Drawing.Bitmap($w, $h)
            $g = [System.Drawing.Graphics]::FromImage($bmp)
            $g.CopyFromScreen($rect.Left, $rect.Top, 0, 0, (New-Object System.Drawing.Size($w, $h)))
            $g.Dispose()
            $bmp.Save((Join-Path $shotDir "test_b_trial_$($t.id).png"), [System.Drawing.Imaging.ImageFormat]::Png)
            $bmp.Dispose()
        }

        # Resolve HWND via AutomationElement.FromHandle()
        $swH = [System.Diagnostics.Stopwatch]::StartNew()
        $rootEl = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
        $swH.Stop()
        $row.uia_from_handle_ms = [Math]::Round($swH.Elapsed.TotalMilliseconds, 2)

        if ($null -eq $rootEl) {
            throw "AutomationElement.FromHandle returned null"
        }
        $row.root_name = $rootEl.Current.Name
        $row.root_control_type = $rootEl.Current.ControlType.ProgrammaticName

        # Targeted descendant resolution for Button controls
        $swD = [System.Diagnostics.Stopwatch]::StartNew()
        $btnCond = New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::Button
        )
        $buttons = $rootEl.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
        $swD.Stop()
        $row.uia_descendant_resolve_ms = [Math]::Round($swD.Elapsed.TotalMilliseconds, 2)
        $row.button_descendants_count = $buttons.Count

        $btnNames = @()
        $targetEl = $null
        for ($i = 0; $i -lt $buttons.Count; $i++) {
            $b = $buttons.Item($i)
            $bn = $b.Current.Name
            $btnNames += $bn
            if ($bn -eq "Approve Target") {
                $targetEl = $b
            }
        }
        $row.button_names = $btnNames

        if ($null -eq $targetEl) {
            $row.failure_reason = "Targeted descendant 'Approve Target' button not found"
        } else {
            $row.resolved_target_name = $targetEl.Current.Name
            $row.resolved_target_automation_id = $targetEl.Current.AutomationId
            $pats = $targetEl.GetSupportedPatterns() | ForEach-Object { $_.ProgrammaticName }
            $row.supported_patterns = @($pats)
            $invObj = $null
            $hasInvoke = $targetEl.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invObj)
            $row.invoke_pattern_available = [bool]$hasInvoke

            if (-not $hasInvoke) {
                $row.failure_reason = "InvokePattern unavailable on 'Approve Target'"
            } else {
                $swInv = [System.Diagnostics.Stopwatch]::StartNew()
                ([System.Windows.Automation.InvokePattern]$invObj).Invoke()
                $swInv.Stop()
                $row.invoke_ms = [Math]::Round($swInv.Elapsed.TotalMilliseconds, 2)
                $row.invoked = $true

                # Pump messages to capture any post-invoke WinEvents
                $bridge.PumpMessages(300)

                $postState = Get-Content $stateFile -Raw | ConvertFrom-Json
                $row.postcondition_status = $postState.status
                $row.postcondition_target_clicks = [int]$postState.target_clicks
                $row.postcondition_decoy_clicks = [int]$postState.decoy_clicks
                if ($postState.status -eq "TARGET_APPROVED_COUNT=1" -and $postState.target_clicks -eq 1 -and $postState.decoy_clicks -eq 0) {
                    $row.passed = $true
                } else {
                    $row.failure_reason = "Postcondition mismatch: $($postState.status)"
                }
            }
        }

        # Analyze captured WinEvents
        $allEv = $bridge.Events
        $row.total_raw_events = $allEv.Count
        $targetEv = @($allEv | Where-Object { $_.Pid -eq [uint32]$proc.Id })
        $row.target_pid_events = $targetEv.Count
        $row.irrelevant_events = $allEv.Count - $targetEv.Count

        $row.saw_create = [bool]($targetEv | Where-Object { $_.EventId -eq 0x8000 })
        $row.saw_show = [bool]($targetEv | Where-Object { $_.EventId -eq 0x8002 })
        $row.saw_foreground = [bool]($targetEv | Where-Object { $_.EventId -eq 0x0003 })
        $row.saw_invoked = [bool]($targetEv | Where-Object { $_.EventId -eq 0x8013 })

        $missed = @()
        if (-not $row.saw_create) { $missed += "EVENT_OBJECT_CREATE" }
        if (-not $row.saw_show) { $missed += "EVENT_OBJECT_SHOW" }
        if (-not $row.saw_foreground) { $missed += "EVENT_SYSTEM_FOREGROUND" }
        if (-not $row.saw_invoked) { $missed += "EVENT_OBJECT_INVOKED" }
        $row.missed_lifecycle_events = $missed

        $accAttempts = @($targetEv | Where-Object { $_.AccHr -ne -999 })
        $accOk = @($accAttempts | Where-Object { $_.AccHr -eq 0 })
        $row.acc_from_event_attempts = $accAttempts.Count
        $row.acc_from_event_success = $accOk.Count
        $row.acc_sample_names = @($accOk | Select-Object -ExpandProperty AccName -Unique | Where-Object { $_ } | Select-Object -First 8)

        # Save detailed sample of target events + summary of non-target events for raw log
        foreach ($e in $allEv) {
            if ($e.Pid -eq [uint32]$proc.Id -or $rawEventsAll.Count -lt 200) {
                $rawEventsAll += [pscustomobject]@{
                    trial = $t.id
                    event_id = ("0x{0:X4}" -f $e.EventId)
                    event_name = $eventNames[[int]$e.EventId]
                    hwnd = $e.HwndLong
                    id_object = $e.IdObject
                    id_child = $e.IdChild
                    pid = $e.Pid
                    is_target_pid = ($e.Pid -eq [uint32]$proc.Id)
                    title = $e.WindowTitle
                    class = $e.WindowClass
                    acc_hr = $e.AccHr
                    acc_name = $e.AccName
                    acc_role = $e.AccRole
                }
            }
        }
    } catch {
        $row.failure_reason = $_.Exception.Message
    } finally {
        $bridge.StopHooks()
        $swTotal.Stop()
        $row.total_ms = [Math]::Round($swTotal.Elapsed.TotalMilliseconds, 2)
        Set-Content -Path $cmdFile -Value "CLOSE" -Encoding UTF8
        if (-not $proc.WaitForExit(3000)) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }

    $results += [pscustomobject]$row
    Write-Output "Trial $($t.id) [$($t.desc)]: passed=$($row.passed) raw_ev=$($row.total_raw_events) target_ev=$($row.target_pid_events) acc_ok=$($row.acc_from_event_success)/$($row.acc_from_event_attempts) missed=$($row.missed_lifecycle_events -join ',') status='$($row.postcondition_status)'"
}

$outJson = Join-Path $logDir "test_b_results.json"
$outRaw = Join-Path $logDir "test_b_raw_events.json"
$results | ConvertTo-Json -Depth 8 | Set-Content -Path $outJson -Encoding UTF8
$rawEventsAll | ConvertTo-Json -Depth 5 | Set-Content -Path $outRaw -Encoding UTF8
$passedCount = ($results | Where-Object { $_.passed }).Count
Write-Output "TEST_B_SUMMARY: $passedCount / $($results.Count) PASSED. Results saved to $outJson"
