param(
    [string]$ValDir = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432"
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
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

function Await-WinRT {
    param($WinRtTask, [Type]$ResultType)
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

function Invoke-OcrOnPngBytes {
    param([byte[]]$PngBytes, $OcrEngine)
    $memStream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $writer = New-Object Windows.Storage.Streams.DataWriter($memStream)
    $writer.WriteBytes($PngBytes)
    $null = Await-WinRT ($writer.StoreAsync()) ([uint32])
    $null = Await-WinRT ($writer.FlushAsync()) ([bool])
    $memStream.Seek(0)
    $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($memStream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $softwareBitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $ocrResult = Await-WinRT ($OcrEngine.RecognizeAsync($softwareBitmap)) ([Windows.Media.Ocr.OcrResult])
    $writer.DetachStream() | Out-Null
    $writer.Dispose()
    $memStream.Dispose()
    return $ocrResult
}

Add-Type @"
using System;
using System.Runtime.InteropServices;
public struct RECT {
    public int Left; public int Top; public int Right; public int Bottom;
}
public static class Win32Helper {
    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);
}
"@

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {
    throw "Failed to initialize Windows.Media.Ocr engine"
}

$fixtureScript = Join-Path $ValDir "fixtures\disposable_wpf_fixture.ps1"
$logDir = Join-Path $ValDir "logs"
$shotDir = Join-Path $ValDir "screenshots"

# 12 trials covering varied positions and simulated WPF layout scales
$trials = @(
    @{ id = 1;  left = 60;   top = 60;   scale = 1.00; desc = "top-left 100%" },
    @{ id = 2;  left = 300;  top = 120;  scale = 1.00; desc = "upper-left-mid 100%" },
    @{ id = 3;  left = 700;  top = 260;  scale = 1.00; desc = "center 100%" },
    @{ id = 4;  left = 1250; top = 80;   scale = 1.00; desc = "top-right 100%" },
    @{ id = 5;  left = 120;  top = 620;  scale = 1.00; desc = "lower-left 100%" },
    @{ id = 6;  left = 1100; top = 540;  scale = 1.25; desc = "lower-right 125% layout scale" },
    @{ id = 7;  left = 200;  top = 140;  scale = 1.25; desc = "upper-left 125% layout scale" },
    @{ id = 8;  left = 600;  top = 200;  scale = 1.50; desc = "center 150% layout scale" },
    @{ id = 9;  left = 100;  top = 100;  scale = 1.50; desc = "top-left 150% layout scale" },
    @{ id = 10; left = 500;  top = 120;  scale = 1.75; desc = "center-high 175% layout scale" },
    @{ id = 11; left = 40;   top = 40;   scale = 2.00; desc = "top-left 200% layout scale" },
    @{ id = 12; left = 900;  top = 400;  scale = 0.85; desc = "mid-right 85% downscaled" }
)

$results = @()

foreach ($t in $trials) {
    $swTotal = [System.Diagnostics.Stopwatch]::StartNew()
    $stateFile = Join-Path $logDir "test_a_trial_$($t.id)_state.json"
    $cmdFile = Join-Path $logDir "test_a_trial_$($t.id)_cmd.txt"
    $shotPath = Join-Path $shotDir "test_a_trial_$($t.id).png"
    $title = "R32_TestA_Trial_$($t.id)"

    if (Test-Path $stateFile) { Remove-Item $stateFile -Force }
    if (Test-Path $cmdFile) { Remove-Item $cmdFile -Force }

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

    $row = [ordered]@{
        trial = $t.id
        desc = $t.desc
        left = $t.left
        top = $t.top
        layout_scale = $t.scale
        os_dpi = "96x96"
        title = $title
        fixture_pid = $proc.Id
        fixture_hwnd = $null
        screenshot = $shotPath
        capture_ms = $null
        ocr_ms = $null
        uia_resolve_ms = $null
        invoke_ms = $null
        total_ms = $null
        ocr_lines = @()
        matched_line = $null
        ocr_bbox_screen = $null
        ocr_center_screen = $null
        resolved_name = $null
        resolved_control_type = $null
        resolved_automation_id = $null
        resolved_bounds = $null
        supported_patterns = @()
        invoke_pattern_available = $false
        invoked = $false
        wrong_element = $false
        ocr_error = $null
        postcondition_status = $null
        postcondition_target_clicks = 0
        postcondition_decoy_clicks = 0
        passed = $false
        failure_reason = $null
    }

    try {
        # Wait for fixture state file with hwnd
        $waitDeadline = (Get-Date).AddSeconds(10)
        $hwndInt = 0
        while ((Get-Date) -lt $waitDeadline) {
            if (Test-Path $stateFile) {
                $st = Get-Content $stateFile -Raw | ConvertFrom-Json
                if ($st.hwnd) {
                    $hwndInt = [int64]$st.hwnd
                    break
                }
            }
            Start-Sleep -Milliseconds 100
        }
        if ($hwndInt -eq 0) {
            throw "Fixture window did not report HWND in time"
        }
        $hwnd = [IntPtr]$hwndInt
        $row.fixture_hwnd = $hwndInt
        $null = [Win32Helper]::SetForegroundWindow($hwnd)
        Start-Sleep -Milliseconds 350

        # 1. Capture window rect
        $swCap = [System.Diagnostics.Stopwatch]::StartNew()
        $rect = New-Object RECT
        $null = [Win32Helper]::GetWindowRect($hwnd, [ref]$rect)
        $w = [Math]::Max(1, $rect.Right - $rect.Left)
        $h = [Math]::Max(1, $rect.Bottom - $rect.Top)

        $bmp = New-Object System.Drawing.Bitmap($w, $h)
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.CopyFromScreen($rect.Left, $rect.Top, 0, 0, (New-Object System.Drawing.Size($w, $h)))
        $g.Dispose()
        $bmp.Save($shotPath, [System.Drawing.Imaging.ImageFormat]::Png)

        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $pngBytes = $ms.ToArray()
        $ms.Dispose()
        $bmp.Dispose()
        $swCap.Stop()
        $row.capture_ms = [Math]::Round($swCap.Elapsed.TotalMilliseconds, 2)

        # 2. Run Windows.Media.Ocr
        $swOcr = [System.Diagnostics.Stopwatch]::StartNew()
        $ocrResult = Invoke-OcrOnPngBytes -PngBytes $pngBytes -OcrEngine $engine
        $swOcr.Stop()
        $row.ocr_ms = [Math]::Round($swOcr.Elapsed.TotalMilliseconds, 2)

        $lines = @()
        $targetWords = @()
        foreach ($line in $ocrResult.Lines) {
            $lines += $line.Text
            if ($line.Text -match "Approve\s+Target") {
                # compute tight union rect of words in "Approve Target"
                $wList = @($line.Words)
                $foundPair = $false
                for ($i = 0; $i -lt $wList.Count - 1; $i++) {
                    if ($wList[$i].Text -match "^Approve$" -and $wList[$i+1].Text -match "^Target$") {
                        $r1 = $wList[$i].BoundingRect
                        $r2 = $wList[$i+1].BoundingRect
                        $xMin = [Math]::Min($r1.X, $r2.X)
                        $yMin = [Math]::Min($r1.Y, $r2.Y)
                        $xMax = [Math]::Max($r1.X + $r1.Width, $r2.X + $r2.Width)
                        $yMax = [Math]::Max($r1.Y + $r1.Height, $r2.Y + $r2.Height)
                        $targetWords = @($xMin, $yMin, ($xMax - $xMin), ($yMax - $yMin), $line.Text)
                        $foundPair = $true
                        break
                    }
                }
                if (-not $foundPair -and $wList.Count -gt 0) {
                    $xMin = ($wList | ForEach-Object { $_.BoundingRect.X } | Measure-Object -Minimum).Minimum
                    $yMin = ($wList | ForEach-Object { $_.BoundingRect.Y } | Measure-Object -Minimum).Minimum
                    $xMax = ($wList | ForEach-Object { $_.BoundingRect.X + $_.BoundingRect.Width } | Measure-Object -Maximum).Maximum
                    $yMax = ($wList | ForEach-Object { $_.BoundingRect.Y + $_.BoundingRect.Height } | Measure-Object -Maximum).Maximum
                    $targetWords = @($xMin, $yMin, ($xMax - $xMin), ($yMax - $yMin), $line.Text)
                }
            }
        }
        $row.ocr_lines = $lines

        if ($targetWords.Count -eq 0) {
            $row.ocr_error = "Target label 'Approve Target' not found in OCR output"
            $row.failure_reason = $row.ocr_error
        } else {
            $bx = [double]$targetWords[0]
            $by = [double]$targetWords[1]
            $bw = [double]$targetWords[2]
            $bh = [double]$targetWords[3]
            $row.matched_line = [string]$targetWords[4]

            $sx = $rect.Left + $bx
            $sy = $rect.Top + $by
            $cx = [int][Math]::Round($sx + ($bw / 2.0))
            $cy = [int][Math]::Round($sy + ($bh / 2.0))
            $row.ocr_bbox_screen = @{ x = [Math]::Round($sx,1); y = [Math]::Round($sy,1); w = [Math]::Round($bw,1); h = [Math]::Round($bh,1) }
            $row.ocr_center_screen = @{ x = $cx; y = $cy }

            # 3. Resolve via AutomationElement.FromPoint()
            $swUia = [System.Diagnostics.Stopwatch]::StartNew()
            $pt = New-Object System.Windows.Point($cx, $cy)
            $el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
            $swUia.Stop()
            $row.uia_resolve_ms = [Math]::Round($swUia.Elapsed.TotalMilliseconds, 2)

            if ($null -eq $el) {
                $row.failure_reason = "AutomationElement.FromPoint returned null"
            } else {
                $cur = $el.Current
                $row.resolved_name = $cur.Name
                $row.resolved_control_type = $cur.ControlType.ProgrammaticName
                $row.resolved_automation_id = $cur.AutomationId
                $br = $cur.BoundingRectangle
                $row.resolved_bounds = @{ x = [Math]::Round($br.X,1); y = [Math]::Round($br.Y,1); w = [Math]::Round($br.Width,1); h = [Math]::Round($br.Height,1) }

                $pats = $el.GetSupportedPatterns() | ForEach-Object { $_.ProgrammaticName }
                $row.supported_patterns = @($pats)
                $invObj = $null
                $hasInvoke = $el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invObj)
                $row.invoke_pattern_available = [bool]$hasInvoke

                if ($cur.Name -ne "Approve Target" -or $cur.ControlType.ProgrammaticName -ne "ControlType.Button") {
                    $row.wrong_element = $true
                    $row.failure_reason = "Resolved wrong element: '$($cur.Name)' ($($cur.ControlType.ProgrammaticName))"
                } elseif (-not $hasInvoke) {
                    $row.failure_reason = "InvokePattern unavailable on resolved element"
                } else {
                    # 6. Invoke ONLY the designated test button
                    $swInv = [System.Diagnostics.Stopwatch]::StartNew()
                    $invPattern = [System.Windows.Automation.InvokePattern]$invObj
                    $invPattern.Invoke()
                    $swInv.Stop()
                    $row.invoke_ms = [Math]::Round($swInv.Elapsed.TotalMilliseconds, 2)
                    $row.invoked = $true

                    Start-Sleep -Milliseconds 200
                    # 7. Independently verify fixture resulting state
                    $postState = Get-Content $stateFile -Raw | ConvertFrom-Json
                    $row.postcondition_status = $postState.status
                    $row.postcondition_target_clicks = [int]$postState.target_clicks
                    $row.postcondition_decoy_clicks = [int]$postState.decoy_clicks
                    if ($postState.status -eq "TARGET_APPROVED_COUNT=1" -and $postState.target_clicks -eq 1 -and $postState.decoy_clicks -eq 0) {
                        $row.passed = $true
                    } else {
                        $row.failure_reason = "Postcondition mismatch: status=$($postState.status), target=$($postState.target_clicks), decoy=$($postState.decoy_clicks)"
                    }
                }
            }
        }
    } catch {
        $row.failure_reason = $_.Exception.Message
    } finally {
        $swTotal.Stop()
        $row.total_ms = [Math]::Round($swTotal.Elapsed.TotalMilliseconds, 2)
        Set-Content -Path $cmdFile -Value "CLOSE" -Encoding UTF8
        if (-not $proc.WaitForExit(3000)) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }

    $results += [pscustomobject]$row
    Write-Output "Trial $($t.id) [$($t.desc)]: passed=$($row.passed) resolved='$($row.resolved_name)' invoke=$($row.invoked) status='$($row.postcondition_status)' ocr_ms=$($row.ocr_ms) reason='$($row.failure_reason)'"
}

$outJson = Join-Path $logDir "test_a_results.json"
$results | ConvertTo-Json -Depth 8 | Set-Content -Path $outJson -Encoding UTF8
$passedCount = ($results | Where-Object { $_.passed }).Count
Write-Output "TEST_A_SUMMARY: $passedCount / $($results.Count) PASSED. Results saved to $outJson"
