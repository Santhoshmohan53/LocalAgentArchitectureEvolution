$OutDir = "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_candidate7"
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

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
foreach ($fn in @("tier1_changed_crop_blocker.png", "tier1_changed_crop_clean.png")) {
    $p = Join-Path $OutDir $fn
    $bytes = [System.IO.File]::ReadAllBytes($p)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $ms = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $wr = New-Object Windows.Storage.Streams.DataWriter($ms)
    $wr.WriteBytes($bytes)
    $null = Await-WinRT ($wr.StoreAsync()) ([uint32])
    $null = Await-WinRT ($wr.FlushAsync()) ([bool])
    $ms.Seek(0)
    $dec = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ms)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Await-WinRT ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await-WinRT ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $sw.Stop()
    $wr.DetachStream() | Out-Null; $wr.Dispose(); $ms.Dispose()
    $txt = ($res.Text).Trim()
    $hit = $txt.ToLower() -match "captcha|verify you are human|i am not a robot|cloudflare|security check|two-factor|2fa|one-time password|enter verification code"
    Write-Output "$fn -> ocr_ms=$([Math]::Round($sw.Elapsed.TotalMilliseconds,2)) blocker_hit=$hit text='$txt'"
}
