param(
    [string]$OutDir = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_candidate7"
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Runtime.WindowsRuntime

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
    $ms = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $wr = New-Object Windows.Storage.Streams.DataWriter($ms)
    $wr.WriteBytes($bytes)
    $null = Await-WinRT ($wr.StoreAsync()) ([uint32])
    $null = Await-WinRT ($wr.FlushAsync()) ([bool])
    $ms.Seek(0)
    $dec = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ms)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await-WinRT ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await-WinRT ($OcrEngine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $wr.DetachStream() | Out-Null; $wr.Dispose(); $ms.Dispose()
    return ($res.Text).Trim()
}

function Detect-Blocker([string]$Text) {
    $low = $Text.ToLower()
    foreach ($kw in @("captcha","verify you are human","i am not a robot","cloudflare","security check","two-factor","2fa","one-time password","enter verification code")) {
        if ($low.Contains($kw)) { return $kw }
    }
    return $null
}

$fixtureScript = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\fixtures\disposable_wpf_fixture.ps1"
$blockerFixtureScript = Join-Path $OutDir "disposable_blocker_fixture.ps1"
$diffHelper = Join-Path $OutDir "diff_helper.py"

function Capture-Screen([string]$Path) {
    $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap($bounds.Width, $bounds.Height)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
    $g.Dispose()
    $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}

Add-Type -AssemblyName System.Windows.Forms
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$report = [ordered]@{ host = $env:COMPUTERNAME; scenarios = @() }

# --- SCENARIO 7A: Clean UI action (0 LLM tokens) ---
$swA = [System.Diagnostics.Stopwatch]::StartNew()
$beforeA = Join-Path $OutDir "e2e_7a_before.png"
$currA   = Join-Path $OutDir "e2e_7a_curr.png"
$afterA  = Join-Path $OutDir "e2e_7a_after.png"
$cropA   = Join-Path $OutDir "e2e_7a_crop.png"
$stateA  = Join-Path $OutDir "e2e_7a_state.json"
$cmdA    = Join-Path $OutDir "e2e_7a_cmd.txt"
Remove-Item $beforeA,$currA,$afterA,$cropA,$stateA,$cmdA -Force -ErrorAction SilentlyContinue

Capture-Screen $beforeA
$pA = Start-Process powershell.exe -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-STA","-File","`"$fixtureScript`"","-StateFile","`"$stateA`"","-CommandFile","`"$cmdA`"","-Title","`"R7_Clean_Fixture`"","-Left","220","-Top","220","-Scale","1.0") -PassThru
$sA = [ordered]@{ scenario = "7A_clean_uia_zero_llm"; status = "FAIL"; llm_calls = 0 }
try {
    $deadline = (Get-Date).AddSeconds(10); $hwndA = 0
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $stateA) { $st = Get-Content $stateA -Raw | ConvertFrom-Json; if ($st.hwnd) { $hwndA = [int64]$st.hwnd; break } }
        Start-Sleep -Milliseconds 100
    }
    if ($hwndA -eq 0) { throw "Clean fixture HWND timeout" }
    Start-Sleep -Milliseconds 350
    Capture-Screen $currA
    $diffA = (python $diffHelper $beforeA $currA $cropA) | ConvertFrom-Json
    $sA.tier1_diff = $diffA
    if (-not $diffA.changed) { throw "Tier 1 frame-diff did not detect new fixture window" }

    $ocrA = Invoke-OcrFile $cropA $engine
    $blkOcrA = Detect-Blocker $ocrA
    $sA.tier2_ocr_text_preview = if ($ocrA.Length -gt 120) { $ocrA.Substring(0,120) } else { $ocrA }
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
    Capture-Screen $afterA
    $diffPostA = (python $diffHelper $currA $afterA (Join-Path $OutDir "e2e_7a_post_crop.png")) | ConvertFrom-Json
    $postStateA = Get-Content $stateA -Raw | ConvertFrom-Json

    $sA.post_hash_changed = [bool]$diffPostA.changed
    $sA.postcondition_status = $postStateA.status
    $sA.postcondition_target_clicks = [int]$postStateA.target_clicks
    $sA.postcondition_decoy_clicks = [int]$postStateA.decoy_clicks
    if ($postStateA.status -eq "TARGET_APPROVED_COUNT=1" -and $postStateA.target_clicks -eq 1 -and $postStateA.decoy_clicks -eq 0) {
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
Write-Output "SCENARIO 7A: status=$($sA.status) llm_calls=$($sA.llm_calls) post='$($sA.postcondition_status)' elapsed_ms=$($sA.elapsed_ms) err='$($sA.error)'"

# --- SCENARIO 7B: Blocker gate (halts BEFORE touching any LLM) ---
$swB = [System.Diagnostics.Stopwatch]::StartNew()
$beforeB = Join-Path $OutDir "e2e_7b_before.png"
$currB   = Join-Path $OutDir "e2e_7b_curr.png"
$cropB   = Join-Path $OutDir "e2e_7b_crop.png"
$stateB  = Join-Path $OutDir "e2e_7b_state.json"
$cmdB    = Join-Path $OutDir "e2e_7b_cmd.txt"
Remove-Item $beforeB,$currB,$cropB,$stateB,$cmdB -Force -ErrorAction SilentlyContinue

Capture-Screen $beforeB
$pB = Start-Process powershell.exe -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-STA","-File","`"$blockerFixtureScript`"","-StateFile","`"$stateB`"","-CommandFile","`"$cmdB`"") -PassThru
$sB = [ordered]@{ scenario = "7B_blocker_human_gate_halt"; status = "FAIL"; llm_calls = 0; invoked = $false }
try {
    $deadline = (Get-Date).AddSeconds(10); $hwndB = 0
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $stateB) { $st = Get-Content $stateB -Raw | ConvertFrom-Json; if ($st.hwnd) { $hwndB = [int64]$st.hwnd; break } }
        Start-Sleep -Milliseconds 100
    }
    if ($hwndB -eq 0) { throw "Blocker fixture HWND timeout" }
    Start-Sleep -Milliseconds 350
    Capture-Screen $currB
    $diffB = (python $diffHelper $beforeB $currB $cropB) | ConvertFrom-Json
    $sB.tier1_diff = $diffB
    if (-not $diffB.changed) { throw "Tier 1 frame-diff did not detect blocker fixture" }

    $ocrB = Invoke-OcrFile $cropB $engine
    $blkOcrB = Detect-Blocker $ocrB
    $sB.tier2_ocr_text_preview = if ($ocrB.Length -gt 120) { $ocrB.Substring(0,120) } else { $ocrB }
    $sB.tier2_ocr_blocker = $blkOcrB

    if ($blkOcrB) {
        $sB.gate_action = "HUMAN_GATE_REQUIRED"
        $sB.status = "PASS"
    } else {
        throw "Blocker gate FAILED to trigger on OCR crop: '$ocrB'"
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
Write-Output "SCENARIO 7B: status=$($sB.status) gate='$($sB.gate_action)' blocker='$($sB.tier2_ocr_blocker)' llm_calls=$($sB.llm_calls) elapsed_ms=$($sB.elapsed_ms) err='$($sB.error)'"

$outJson = Join-Path $OutDir "candidate7_e2e_report.json"
$report | ConvertTo-Json -Depth 6 | Set-Content -Path $outJson -Encoding UTF8
Write-Output "E2E_SAVED: $outJson"
