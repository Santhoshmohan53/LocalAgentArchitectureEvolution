param(
    [string]$OutDir = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_candidate7"
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Runtime.WindowsRuntime

Add-Type @"
using System;
using System.Runtime.InteropServices;
public struct WRECT {
    public int Left; public int Top; public int Right; public int Bottom;
}
public static class WinRectApi {
    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out WRECT lpRect);
    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);
}
"@

$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($WinRtTask, [Type]$ResultType) {
    $t = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $t.Wait(-1) | Out-Null
    return $t.Result
}

function Invoke-OcrFile([string]$PngPath, $OcrEngine) {
    $bytes = [System.IO.File]::ReadAllBytes($PngPath)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $ms = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $wr = New-Object Windows.Storage.Streams.DataWriter($ms)
    $wr.WriteBytes($bytes)
    $null = Await-WinRT ($wr.StoreAsync()) ([uint32])
    $null = Await-WinRT ($wr.FlushAsync()) ([bool])
    $ms.Seek(0)
    $dec = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ms)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await-WinRT ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await-WinRT ($OcrEngine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $sw.Stop()
    $wr.DetachStream() | Out-Null; $wr.Dispose(); $ms.Dispose()
    return [pscustomobject]@{
        text = ($res.Text).Trim()
        ocr_ms = [Math]::Round($sw.Elapsed.TotalMilliseconds, 2)
    }
}

function Detect-Blocker([string]$Text) {
    $low = $Text.ToLower()
    foreach ($kw in @("captcha","verify you are human","i am not a robot","cloudflare","security check","two-factor","2fa","one-time password","enter verification code")) {
        if ($low.Contains($kw)) { return $kw }
    }
    return $null
}

function Capture-WindowRect([IntPtr]$Hwnd, [string]$Path) {
    $null = [WinRectApi]::SetForegroundWindow($Hwnd)
    $r = New-Object WRECT
    $null = [WinRectApi]::GetWindowRect($Hwnd, [ref]$r)
    $w = [Math]::Max(1, $r.Right - $r.Left)
    $h = [Math]::Max(1, $r.Bottom - $r.Top)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $bmp = New-Object System.Drawing.Bitmap($w, $h)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($r.Left, $r.Top, 0, 0, (New-Object System.Drawing.Size($w, $h)))
    $g.Dispose()
    $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    $sw.Stop()
    return [pscustomobject]@{
        width = $w; height = $h; area_px = ($w * $h)
        rect = @($r.Left, $r.Top, $r.Right, $r.Bottom)
        capture_ms = [Math]::Round($sw.Elapsed.TotalMilliseconds, 2)
    }
}

$fixtureScript = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\fixtures\disposable_wpf_fixture.ps1"
$blockerFixtureScript = Join-Path $OutDir "disposable_blocker_fixture.ps1"
$diffHelper = Join-Path $OutDir "diff_helper.py"
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()

$report = [ordered]@{
    host = $env:COMPUTERNAME
    mode = "window_scoped_capture_and_diff"
    scenarios = @()
}

# --- SCENARIO 7A SCOPED ---
$swA = [System.Diagnostics.Stopwatch]::StartNew()
$winBeforeA = Join-Path $OutDir "e2e_7a_scoped_before.png"
$winAfterA  = Join-Path $OutDir "e2e_7a_scoped_after.png"
$winCropA   = Join-Path $OutDir "e2e_7a_scoped_post_crop.png"
$stateA     = Join-Path $OutDir "e2e_7a_scoped_state.json"
$cmdA       = Join-Path $OutDir "e2e_7a_scoped_cmd.txt"
Remove-Item $winBeforeA,$winAfterA,$winCropA,$stateA,$cmdA -Force -ErrorAction SilentlyContinue

$pA = Start-Process powershell.exe -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-STA","-File","`"$fixtureScript`"","-StateFile","`"$stateA`"","-CommandFile","`"$cmdA`"","-Title","`"R7_Scoped_Clean`"","-Left","220","-Top","220","-Scale","1.0") -PassThru
$sA = [ordered]@{ scenario = "7A_scoped_clean_uia_zero_llm"; status = "FAIL"; llm_calls = 0 }
try {
    $deadline = (Get-Date).AddSeconds(10); $hwndA = 0
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $stateA) { $st = Get-Content $stateA -Raw | ConvertFrom-Json; if ($st.hwnd) { $hwndA = [int64]$st.hwnd; break } }
        Start-Sleep -Milliseconds 100
    }
    if ($hwndA -eq 0) { throw "Clean fixture HWND timeout" }
    Start-Sleep -Milliseconds 350

    $capA = Capture-WindowRect ([IntPtr]$hwndA) $winBeforeA
    $sA.window_capture = $capA

    $ocrA = Invoke-OcrFile $winBeforeA $engine
    $blkOcrA = Detect-Blocker $ocrA.text
    $sA.tier2_ocr_ms = $ocrA.ocr_ms
    $sA.tier2_ocr_text = $ocrA.text
    $sA.tier2_ocr_blocker = $blkOcrA

    $rootA = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hwndA)
    $allDescA = $rootA.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $uiaTextA = (@(for ($i=0; $i -lt $allDescA.Count; $i++) { $allDescA.Item($i).Current.Name }) | Where-Object { $_ }) -join " | "
    $blkUiaA = Detect-Blocker $uiaTextA
    $sA.tier2_uia_blocker = $blkUiaA
    if ($blkOcrA -or $blkUiaA) { throw "Unexpected blocker hit on clean fixture" }

    $btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    $btns = $rootA.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
    $targetBtn = $null
    for ($i=0; $i -lt $btns.Count; $i++) { if ($btns.Item($i).Current.Name -eq "Approve Target") { $targetBtn = $btns.Item($i); break } }
    if (-not $targetBtn) { throw "Approve Target button not found" }
    $invObj = $null
    if (-not $targetBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invObj)) { throw "InvokePattern missing" }
    ([System.Windows.Automation.InvokePattern]$invObj).Invoke()
    Start-Sleep -Milliseconds 300

    $null = Capture-WindowRect ([IntPtr]$hwndA) $winAfterA
    $diffPostA = (python $diffHelper $winBeforeA $winAfterA $winCropA) | ConvertFrom-Json
    $sA.post_diff = $diffPostA
    if ($diffPostA.bbox) {
        $bw = $diffPostA.bbox[2] - $diffPostA.bbox[0]
        $bh = $diffPostA.bbox[3] - $diffPostA.bbox[1]
        $sA.post_diff_area_px = ($bw * $bh)
        $postCropOcr = Invoke-OcrFile $winCropA $engine
        $sA.post_crop_ocr_text = $postCropOcr.text
        $sA.post_crop_ocr_ms = $postCropOcr.ocr_ms
    }

    $postStateA = Get-Content $stateA -Raw | ConvertFrom-Json
    $sA.postcondition_status = $postStateA.status
    $sA.postcondition_target_clicks = [int]$postStateA.target_clicks
    $sA.postcondition_decoy_clicks = [int]$postStateA.decoy_clicks
    if ($postStateA.status -eq "TARGET_APPROVED_COUNT=1" -and $postStateA.target_clicks -eq 1 -and $postStateA.decoy_clicks -eq 0 -and $diffPostA.changed) {
        $sA.status = "PASS"
    }
} catch {
    $sA.error = $_.Exception.Message
} finally {
    $swA.Stop()
    $sA.elapsed_ms = [Math]::Round($swA.Elapsed.TotalMilliseconds, 2)
    Set-Content -Path $cmdA -Value "CLOSE" -Encoding UTF8
    if (-not $pA.WaitForExit(3000)) { Stop-Process -Id $pA.Id -Force -ErrorAction SilentlyContinue }
}
$report.scenarios += [pscustomobject]$sA
Write-Output "SCENARIO 7A SCOPED: status=$($sA.status) win=${($sA.window_capture.width)}x${($sA.window_capture.height)} ocr_ms=$($sA.tier2_ocr_ms) post_bbox=$($sA.post_diff.bbox -join ',') post_crop_ocr='$($sA.post_crop_ocr_text)' status_file='$($sA.postcondition_status)' elapsed_ms=$($sA.elapsed_ms)"

# --- SCENARIO 7B SCOPED ---
$swB = [System.Diagnostics.Stopwatch]::StartNew()
$winCurrB = Join-Path $OutDir "e2e_7b_scoped_curr.png"
$stateB   = Join-Path $OutDir "e2e_7b_scoped_state.json"
$cmdB     = Join-Path $OutDir "e2e_7b_scoped_cmd.txt"
Remove-Item $winCurrB,$stateB,$cmdB -Force -ErrorAction SilentlyContinue

$pB = Start-Process powershell.exe -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-STA","-File","`"$blockerFixtureScript`"","-StateFile","`"$stateB`"","-CommandFile","`"$cmdB`"") -PassThru
$sB = [ordered]@{ scenario = "7B_scoped_blocker_human_gate_halt"; status = "FAIL"; llm_calls = 0; invoked = $false }
try {
    $deadline = (Get-Date).AddSeconds(10); $hwndB = 0
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $stateB) { $st = Get-Content $stateB -Raw | ConvertFrom-Json; if ($st.hwnd) { $hwndB = [int64]$st.hwnd; break } }
        Start-Sleep -Milliseconds 100
    }
    if ($hwndB -eq 0) { throw "Blocker fixture HWND timeout" }
    Start-Sleep -Milliseconds 350

    $capB = Capture-WindowRect ([IntPtr]$hwndB) $winCurrB
    $sB.window_capture = $capB

    $ocrB = Invoke-OcrFile $winCurrB $engine
    $blkOcrB = Detect-Blocker $ocrB.text
    $sB.tier2_ocr_ms = $ocrB.ocr_ms
    $sB.tier2_ocr_text = $ocrB.text
    $sB.tier2_ocr_blocker = $blkOcrB

    if ($blkOcrB) {
        $sB.gate_action = "HUMAN_GATE_REQUIRED"
        $sB.status = "PASS"
    } else {
        throw "Blocker gate FAILED on scoped window OCR: '$($ocrB.text)'"
    }
} catch {
    $sB.error = $_.Exception.Message
} finally {
    $swB.Stop()
    $sB.elapsed_ms = [Math]::Round($swB.Elapsed.TotalMilliseconds, 2)
    Set-Content -Path $cmdB -Value "CLOSE" -Encoding UTF8
    if (-not $pB.WaitForExit(3000)) { Stop-Process -Id $pB.Id -Force -ErrorAction SilentlyContinue }
}
$report.scenarios += [pscustomobject]$sB
Write-Output "SCENARIO 7B SCOPED: status=$($sB.status) win=$($sB.window_capture.width)x$($sB.window_capture.height) ocr_ms=$($sB.tier2_ocr_ms) text='$($sB.tier2_ocr_text)' blocker='$($sB.tier2_ocr_blocker)' elapsed_ms=$($sB.elapsed_ms)"

$outJson = Join-Path $OutDir "candidate7_e2e_scoped_report.json"
$report | ConvertTo-Json -Depth 6 | Set-Content -Path $outJson -Encoding UTF8
Write-Output "SCOPED_E2E_SAVED: $outJson"
