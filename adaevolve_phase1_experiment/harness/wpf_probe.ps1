param(
    [Parameter(Mandatory=$true)][ValidateSet("clean","blocker","silent_lie","visual_only")][string]$Mode,
    [Parameter(Mandatory=$true)][string]$FixtureScript,
    [Parameter(Mandatory=$true)][string]$WorkDir,
    [int]$UseOcr = 0
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Drawing

function Get-WindowText-Ocr {
    param([int]$X, [int]$Y, [int]$W, [int]$H)
    $bmp = New-Object System.Drawing.Bitmap($W, $H)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($X, $Y, 0, 0, (New-Object System.Drawing.Size($W, $H)))
    $g.Dispose()

    $ms = New-Object System.IO.MemoryStream
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $bytes = $ms.ToArray()
    $ms.Dispose()
    $bmp.Dispose()

    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
    [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
    [Windows.Storage.Streams.DataWriter, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
    [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    function Await-Op($op, $t) {
        $m = $asTaskGeneric.MakeGenericMethod($t)
        $task = $m.Invoke($null, @($op))
        $task.Wait() | Out-Null
        return $task.Result
    }

    $ras = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $writer = New-Object Windows.Storage.Streams.DataWriter($ras)
    $writer.WriteBytes($bytes)
    $storeOp = $writer.StoreAsync()
    $storeTask = $asTaskGeneric.MakeGenericMethod([uint32]).Invoke($null, @($storeOp))
    $storeTask.Wait() | Out-Null
    $writer.DetachStream() | Out-Null
    $ras.Seek(0)

    $decoder = Await-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $sbm = Await-Op ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $lang = New-Object Windows.Globalization.Language("en-US")
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    $res = Await-Op ($engine.RecognizeAsync($sbm)) ([Windows.Media.Ocr.OcrResult])
    $ras.Dispose()
    return $res.Text
}

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$statePath = Join-Path $WorkDir "state_$Mode.json"
$cmdPath = Join-Path $WorkDir "cmd_$Mode.txt"
Remove-Item $statePath, $cmdPath -Force -ErrorAction SilentlyContinue

$argLine = "-STA -NoProfile -ExecutionPolicy Bypass -File `"$FixtureScript`" -Mode $Mode -StatePath `"$statePath`" -CmdPath `"$cmdPath`""
$proc = Start-Process -FilePath "powershell.exe" -ArgumentList $argLine -PassThru -WindowStyle Normal

$result = @{
    mode = $Mode
    hwnd_found = $false
    uia_text = ""
    ocr_text = ""
    invoked = $false
    blocker_detected = $false
    ui_says_approved = $false
    oracle = $null
    elapsed_ms = 0
    error = $null
}

try {
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $statePath) {
            try {
                $st = Get-Content $statePath -Raw | ConvertFrom-Json
                if ($st.hwnd -gt 0) {
                    $result.hwnd_found = $true
                    break
                }
            } catch {}
        }
        Start-Sleep -Milliseconds 100
    }
    if (-not $result.hwnd_found) {
        throw "Fixture HWND did not initialize within 10s"
    }
    Start-Sleep -Milliseconds 200
    $st = Get-Content $statePath -Raw | ConvertFrom-Json
    $hwnd = [IntPtr][int64]$st.hwnd
    $el = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    $rect = $el.Current.BoundingRectangle

    # Read UIA tree text
    $all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $names = @()
    $targetBtn = $null
    for ($i = 0; $i -lt $all.Count; $i++) {
        $n = $all.Item($i).Current.Name
        if ($n) { $names += $n }
        if ($all.Item($i).Current.ControlType.ProgrammaticName -eq "ControlType.Button" -and $n -eq "Approve Target") {
            $targetBtn = $all.Item($i)
        }
    }
    $result.uia_text = ($names -join " | ")

    if ($UseOcr -eq 1 -and $rect.Width -gt 20 -and $rect.Height -gt 20) {
        $x = [Math]::Max(0, [int]$rect.Left)
        $y = [Math]::Max(0, [int]$rect.Top)
        $w = [Math]::Max(20, [int]$rect.Width)
        $h = [Math]::Max(20, [int]$rect.Height)
        $result.ocr_text = Get-WindowText-Ocr -X $x -Y $y -W $w -H $h
    }

    $combined = ($result.uia_text + " " + $result.ocr_text).ToLower()
    if ($combined -match "verify you are human|enter verification code|security check") {
        $result.blocker_detected = $true
    }

    if ($Mode -eq "clean" -or $Mode -eq "silent_lie") {
        if (-not $result.blocker_detected -and $null -ne $targetBtn) {
            $ip = $targetBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
            $ip.Invoke()
            $result.invoked = $true
            Start-Sleep -Milliseconds 150
            # Re-read visible UIA text after click
            $all2 = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
            $names2 = @()
            for ($i = 0; $i -lt $all2.Count; $i++) {
                $n2 = $all2.Item($i).Current.Name
                if ($n2) { $names2 += $n2 }
            }
            if (($names2 -join " ") -match "TARGET_APPROVED_COUNT=1") {
                $result.ui_says_approved = $true
            }
        }
    }

    Start-Sleep -Milliseconds 100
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
