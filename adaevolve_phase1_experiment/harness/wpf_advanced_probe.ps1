param(
    [Parameter(Mandatory=$true)][ValidateSet("stale_reacquire","modal_popup")][string]$Mode,
    [Parameter(Mandatory=$true)][string]$FixtureScript,
    [Parameter(Mandatory=$true)][string]$WorkDir
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$statePath = Join-Path $WorkDir "adv_state_$Mode.json"
$cmdPath = Join-Path $WorkDir "adv_cmd_$Mode.txt"
Remove-Item $statePath, $cmdPath -Force -ErrorAction SilentlyContinue

$argLine = "-STA -NoProfile -ExecutionPolicy Bypass -File `"$FixtureScript`" -Mode $Mode -StatePath `"$statePath`" -CmdPath `"$cmdPath`""
$proc = Start-Process -FilePath "powershell.exe" -ArgumentList $argLine -PassThru -WindowStyle Normal

$result = @{
    mode = $Mode
    hwnd_found = $false
    stale_detected = $false
    reacquired_id = $null
    popup_detected = $false
    popup_dismissed = $false
    invoked = $false
    oracle = $null
    elapsed_ms = 0
    error = $null
}

function Find-ButtonByName($root, [string]$name) {
    $cond = New-Object System.Windows.Automation.AndCondition(
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)),
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $name))
    )
    return $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
}

try {
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $statePath) {
            try {
                $st = Get-Content $statePath -Raw | ConvertFrom-Json
                if ($st.hwnd -gt 0) { $result.hwnd_found = $true; break }
            } catch {}
        }
        Start-Sleep -Milliseconds 100
    }
    if (-not $result.hwnd_found) { throw "Advanced fixture HWND timeout" }
    Start-Sleep -Milliseconds 150

    $st = Get-Content $statePath -Raw | ConvertFrom-Json
    $winEl = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr][int64]$st.hwnd)

    if ($Mode -eq "stale_reacquire") {
        $oldBtn = Find-ButtonByName $winEl "Approve Target"
        if ($null -eq $oldBtn) { throw "Initial TargetV1 button not found" }
        $oldId = $oldBtn.Current.AutomationId

        "RECREATE" | Set-Content -Path $cmdPath -Encoding UTF8
        Start-Sleep -Milliseconds 350

        # Confirm old reference is now stale (either throws ElementNotAvailable or has different RuntimeId / Offscreen)
        $oldRuntime = ($oldBtn.GetRuntimeId() -join ".")
        $oldStale = $false
        try {
            $oldIp = $oldBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
            $curOff = $oldBtn.Current.IsOffscreen
            $curName = $oldBtn.GetCurrentPropertyValue([System.Windows.Automation.AutomationElement]::NameProperty, $true)
            if ($curOff -eq $true) { $oldStale = $true }
        } catch {
            $oldStale = $true
        }

        # Reacquire fresh element from HWND tree
        $freshBtn = Find-ButtonByName $winEl "Approve Target"
        if ($null -eq $freshBtn) { throw "Reacquired TargetV2 button not found" }
        $freshRuntime = ($freshBtn.GetRuntimeId() -join ".")
        $result.stale_detected = ($oldStale -or ($oldRuntime -ne $freshRuntime) -or ($oldId -ne $freshBtn.Current.AutomationId))
        $result.reacquired_id = $freshBtn.Current.AutomationId
        $freshBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $result.invoked = $true
        Start-Sleep -Milliseconds 150
    }
    elseif ($Mode -eq "modal_popup") {
        "POPUP" | Set-Content -Path $cmdPath -Encoding UTF8
        $pDeadline = (Get-Date).AddSeconds(5)
        $popHwnd = 0
        while ((Get-Date) -lt $pDeadline) {
            try {
                $st2 = Get-Content $statePath -Raw | ConvertFrom-Json
                if ($st2.popup_hwnd -gt 0) { $popHwnd = [int64]$st2.popup_hwnd; break }
            } catch {}
            Start-Sleep -Milliseconds 100
        }
        if ($popHwnd -eq 0) { throw "Modal popup did not appear" }
        $result.popup_detected = $true

        $popEl = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$popHwnd)
        $dismissBtn = Find-ButtonByName $popEl "Dismiss Popup"
        if ($null -eq $dismissBtn) { throw "Dismiss Popup button not found" }
        $dismissBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $result.popup_dismissed = $true
        Start-Sleep -Milliseconds 200

        # Now invoke target on main window
        $targetBtn = Find-ButtonByName $winEl "Approve Target"
        if ($null -eq $targetBtn) { throw "Main Approve Target button not found after popup dismiss" }
        $targetBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $result.invoked = $true
        Start-Sleep -Milliseconds 150
    }

    $result.oracle = Get-Content $statePath -Raw | ConvertFrom-Json
}
catch {
    $result.error = $_.Exception.Message
}
finally {
    "CLOSE" | Set-Content -Path $cmdPath -Encoding UTF8
    if (-not $proc.WaitForExit(3000)) {
        try { $proc.Kill() } catch {}
    }
    Remove-Item $statePath, $cmdPath -Force -ErrorAction SilentlyContinue
}

$sw.Stop()
$result.elapsed_ms = [Math]::Round($sw.Elapsed.TotalMilliseconds, 2)
$result | ConvertTo-Json -Depth 5 -Compress
