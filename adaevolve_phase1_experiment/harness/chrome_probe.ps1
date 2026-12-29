param(
    [Parameter(Mandatory=$true)][ValidateSet("form","dynamic","multistep")][string]$Mode,
    [Parameter(Mandatory=$true)][string]$Url,
    [Parameter(Mandatory=$true)][string]$ProfileDir
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
if (-not (Test-Path $chrome)) { throw "Chrome not found at $chrome" }
New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$argLine = "--user-data-dir=`"$ProfileDir`" --force-renderer-accessibility --no-first-run --no-default-browser-check --disable-background-networking --disable-sync --window-size=900,650 --new-window `"$Url`""
$proc = Start-Process -FilePath $chrome -ArgumentList $argLine -PassThru

$res = @{
    mode = $Mode
    window_found = $false
    steps = @()
    error = $null
    elapsed_ms = 0
}

function Find-ChromeDoc($procId) {
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $winCond = New-Object System.Windows.Automation.AndCondition(
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $procId)),
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window))
    )
    $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $winCond)
    for ($i = 0; $i -lt $wins.Count; $i++) {
        $docCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)
        $doc = $wins.Item($i).FindFirst([System.Windows.Automation.TreeScope]::Descendants, $docCond)
        if ($null -ne $doc) { return $doc }
    }
    return $null
}

function Wait-ForElement($doc, $ctrlType, [string]$name, [int]$timeoutSec = 8) {
    $dl = (Get-Date).AddSeconds($timeoutSec)
    $cond = New-Object System.Windows.Automation.AndCondition(
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $ctrlType)),
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $name))
    )
    while ((Get-Date) -lt $dl) {
        $el = $doc.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
        if ($null -ne $el) { return $el }
        Start-Sleep -Milliseconds 150
    }
    return $null
}

function Get-DocForTitle([string]$titleFragment, [int]$timeoutSec = 10) {
    $dl = (Get-Date).AddSeconds($timeoutSec)
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    while ((Get-Date) -lt $dl) {
        $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)))
        for ($i = 0; $i -lt $wins.Count; $i++) {
            $w = $wins.Item($i)
            if ($w.Current.Name -match [regex]::Escape($titleFragment)) {
                $doc = $w.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)))
                if ($null -ne $doc) { return $doc }
            }
        }
        Start-Sleep -Milliseconds 200
    }
    return $null
}

try {
    $titleMap = @{
        "form" = "AdaEvolve Chrome Form Fixture"
        "dynamic" = "AdaEvolve Chrome Dynamic DOM Fixture"
        "multistep" = "AdaEvolve Chrome Multistep Fixture"
    }
    $doc = Get-DocForTitle $titleMap[$Mode] 12
    if ($null -eq $doc) { throw "Disposable Chrome Document not found via UIA" }
    $res.window_found = $true

    if ($Mode -eq "form") {
        $sup = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Edit) "Supplier Name" 6
        $qref = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Edit) "Quote Reference" 6
        $save = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Button) "Save Draft" 6
        if ($null -eq $sup -or $null -eq $qref -or $null -eq $save) { throw "Form controls missing in UIA tree" }

        $sup.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue("Acme Industrial")
        $qref.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue("Q-2026-041")
        $save.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $res.steps += "filled_and_saved"
        Start-Sleep -Milliseconds 350
    }
    elseif ($Mode -eq "dynamic") {
        $btn = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Button) "Confirm Order" 8
        if ($null -eq $btn) { throw "Dynamic Confirm Order button never appeared" }
        $btn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $res.steps += "waited_and_confirmed"
        Start-Sleep -Milliseconds 350
    }
    elseif ($Mode -eq "multistep") {
        $b1 = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Button) "Start Review" 6
        if ($null -eq $b1) { throw "Step 1 Start Review missing" }
        $b1.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $res.steps += "step1_start"

        $b2 = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Button) "Select Q-2026-041" 6
        if ($null -eq $b2) { throw "Step 2 Select Q-2026-041 missing" }
        $b2.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $res.steps += "step2_select_target"

        $b3 = Wait-ForElement $doc ([System.Windows.Automation.ControlType]::Button) "Complete Review" 6
        if ($null -eq $b3) { throw "Step 3 Complete Review missing" }
        $b3.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $res.steps += "step3_complete"
        Start-Sleep -Milliseconds 350
    }
}
catch {
    $res.error = $_.Exception.Message
}
finally {
    # Kill only Chrome processes whose command line references this disposable ProfileDir
    try {
        $norm = $ProfileDir.Replace("\", "\\")
        Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine -like "*$ProfileDir*" } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    } catch {}
    if (-not $proc.HasExited) {
        try { $proc.Kill() } catch {}
    }
    Start-Sleep -Milliseconds 400
    Remove-Item $ProfileDir -Recurse -Force -ErrorAction SilentlyContinue
}

$sw.Stop()
$res.elapsed_ms = [Math]::Round($sw.Elapsed.TotalMilliseconds, 2)
$res | ConvertTo-Json -Depth 5 -Compress
