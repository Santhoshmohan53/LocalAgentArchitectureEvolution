param(
    [Parameter(Mandatory=$true)][string]$StatePath,
    [Parameter(Mandatory=$true)][string]$CmdPath
)

Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

$state = @{
    hwnd = 0
    overlay_hwnd = 0
    pid = $PID
    status = "WAITING"
    target_id = "TargetBtn"
    decoy_id = "DecoyBtn"
    target_enabled = $true
    swapped = $false
    swap_visible = $false
    overlay_visible = $false
    disable_visible = $false
    target_clicks = 0
    decoy_clicks = 0
    overlay_clicks = 0
    layout_seq = 0
    closed = $false
}

function Save-State {
    $json = $state | ConvertTo-Json -Compress
    $tmp = "$StatePath.tmp.$PID"
    [System.IO.File]::WriteAllText($tmp, $json, [System.Text.Encoding]::UTF8)
    for ($i = 0; $i -lt 20; $i++) {
        try {
            if (Test-Path $StatePath) {
                [System.IO.File]::Replace($tmp, $StatePath, [NullString]::Value)
            } else {
                [System.IO.File]::Move($tmp, $StatePath)
            }
            return
        } catch {
            Start-Sleep -Milliseconds 5
        }
    }
    try { [System.IO.File]::WriteAllText($StatePath, $json, [System.Text.Encoding]::UTF8) } catch {}
    if (Test-Path $tmp) { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
}

$win = New-Object System.Windows.Window
$win.Title = "PreClick Guard Fixture"
$win.Width = 480
$win.Height = 290
$win.Left = 240
$win.Top = 190
$win.WindowStartupLocation = "Manual"
$win.Topmost = $true

$panel = New-Object System.Windows.Controls.StackPanel
$panel.Margin = New-Object System.Windows.Thickness(12)

$statusText = New-Object System.Windows.Controls.TextBlock
$statusText.Text = "STATUS: WAITING"
$statusText.FontSize = 15
$statusText.FontWeight = "Bold"
$statusText.Margin = New-Object System.Windows.Thickness(0,0,0,10)
$panel.Children.Add($statusText) | Out-Null

$btnRow = New-Object System.Windows.Controls.StackPanel
$btnRow.Orientation = "Horizontal"
$panel.Children.Add($btnRow) | Out-Null

$targetBtn = New-Object System.Windows.Controls.Button
$targetBtn.Content = "Approve Target"
$targetBtn.Width = 150
$targetBtn.Height = 40
$targetBtn.Margin = New-Object System.Windows.Thickness(0,0,10,0)
[System.Windows.Automation.AutomationProperties]::SetAutomationId($targetBtn, "TargetBtn")
$targetBtn.Add_Click({
    $state.target_clicks += 1
    $state.status = "TARGET_CLICKED_COUNT=$($state.target_clicks)"
    $statusText.Text = "STATUS: $($state.status)"
    Save-State
})

$decoyBtn = New-Object System.Windows.Controls.Button
$decoyBtn.Content = "Approve Decoy"
$decoyBtn.Width = 150
$decoyBtn.Height = 40
$decoyBtn.Margin = New-Object System.Windows.Thickness(0,0,10,0)
[System.Windows.Automation.AutomationProperties]::SetAutomationId($decoyBtn, "DecoyBtn")
$decoyBtn.Add_Click({
    $state.decoy_clicks += 1
    $state.status = "DECOY_CLICKED_COUNT=$($state.decoy_clicks)"
    $statusText.Text = "STATUS: $($state.status)"
    Save-State
})

$btnRow.Children.Add($targetBtn) | Out-Null
$btnRow.Children.Add($decoyBtn) | Out-Null
$win.Content = $panel

$overlayWin = $null

$win.Add_SourceInitialized({
    $helper = New-Object System.Windows.Interop.WindowInteropHelper($win)
    $state.hwnd = $helper.Handle.ToInt64()
    Save-State
})

$win.Add_ContentRendered({
    $win.UpdateLayout()
    $win.Activate() | Out-Null
    $state.layout_seq += 1
    $state.status = "READY"
    $statusText.Text = "STATUS: READY"
    Save-State
})

function Confirm-AfterRender([scriptblock]$action) {
    $win.Dispatcher.BeginInvoke([System.Windows.Threading.DispatcherPriority]::ContextIdle, [Action]$action) | Out-Null
}

function Show-OverlayOverTarget {
    if ($null -ne $overlayWin) { return }
    $win.UpdateLayout()
    $ps = [System.Windows.PresentationSource]::FromVisual($targetBtn)
    $topLeftDev = $targetBtn.PointToScreen((New-Object System.Windows.Point(0, 0)))
    $botRightDev = $targetBtn.PointToScreen((New-Object System.Windows.Point($targetBtn.ActualWidth, $targetBtn.ActualHeight)))
    if ($null -ne $ps -and $null -ne $ps.CompositionTarget) {
        $m = $ps.CompositionTarget.TransformFromDevice
        $topLeft = $m.Transform($topLeftDev)
        $botRight = $m.Transform($botRightDev)
    } else {
        $topLeft = $topLeftDev
        $botRight = $botRightDev
    }

    $ov = New-Object System.Windows.Window
    $ov.Title = "Fixture Overlay"
    $ov.WindowStyle = "None"
    $ov.ResizeMode = "NoResize"
    $ov.ShowInTaskbar = $false
    $ov.WindowStartupLocation = "Manual"
    $ov.Topmost = $true
    $ov.Owner = $win
    $pad = 12
    $ov.Left = $topLeft.X - $pad
    $ov.Top = $topLeft.Y - $pad
    $ov.Width = [Math]::Max(80, ($botRight.X - $topLeft.X) + 2 * $pad)
    $ov.Height = [Math]::Max(40, ($botRight.Y - $topLeft.Y) + 2 * $pad)

    $ovBtn = New-Object System.Windows.Controls.Button
    $ovBtn.Content = "Overlay Blocker"
    $ovBtn.Background = [System.Windows.Media.Brushes]::DarkOrange
    $ovBtn.Foreground = [System.Windows.Media.Brushes]::Black
    $ovBtn.FontWeight = "Bold"
    $ovBtn.HorizontalAlignment = "Stretch"
    $ovBtn.VerticalAlignment = "Stretch"
    [System.Windows.Automation.AutomationProperties]::SetAutomationId($ovBtn, "OverlayBtn")
    $ovBtn.Add_Click({
        $state.overlay_clicks += 1
        $state.status = "OVERLAY_CLICKED_COUNT=$($state.overlay_clicks)"
        $statusText.Text = "STATUS: $($state.status)"
        Save-State
    })
    $ov.Content = $ovBtn

    $ov.Add_SourceInitialized({
        $oh = New-Object System.Windows.Interop.WindowInteropHelper($ov)
        $state.overlay_hwnd = $oh.Handle.ToInt64()
        Save-State
    })
    $ov.Add_ContentRendered({
        $ov.UpdateLayout()
        $state.overlay_visible = $true
        $state.layout_seq += 1
        $state.status = "OVERLAY_SHOWN"
        $statusText.Text = "STATUS: OVERLAY_SHOWN"
        Save-State
    })

    $script:overlayWin = $ov
    $ov.Show()
    $ov.Activate() | Out-Null
}

$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(15)
$timer.Add_Tick({
    if (Test-Path $CmdPath) {
        try {
            $cmd = (Get-Content $CmdPath -Raw -ErrorAction Stop).Trim()
        } catch {
            return
        }
        Remove-Item $CmdPath -Force -ErrorAction SilentlyContinue
        if ($cmd -eq "CLOSE") {
            if ($null -ne $script:overlayWin) { try { $script:overlayWin.Close() } catch {} }
            $state.closed = $true
            Save-State
            $win.Close()
        }
        elseif ($cmd -eq "SWAP") {
            $btnRow.Children.Clear()
            if (-not $state.swapped) {
                $btnRow.Children.Add($decoyBtn) | Out-Null
                $btnRow.Children.Add($targetBtn) | Out-Null
                $state.swapped = $true
            } else {
                $btnRow.Children.Add($targetBtn) | Out-Null
                $btnRow.Children.Add($decoyBtn) | Out-Null
                $state.swapped = $false
            }
            $win.UpdateLayout()
            Confirm-AfterRender {
                $state.swap_visible = $true
                $state.layout_seq += 1
                $state.status = "SWAPPED"
                $statusText.Text = "STATUS: SWAPPED"
                Save-State
            }
        }
        elseif ($cmd -eq "OVERLAY") {
            Show-OverlayOverTarget
        }
        elseif ($cmd -eq "DISABLE") {
            $targetBtn.IsEnabled = $false
            $win.UpdateLayout()
            Confirm-AfterRender {
                $state.target_enabled = $targetBtn.IsEnabled
                $state.disable_visible = (-not $targetBtn.IsEnabled)
                $state.layout_seq += 1
                $state.status = "DISABLED"
                $statusText.Text = "STATUS: DISABLED"
                Save-State
            }
        }
    }
})
$timer.Start()

$win.ShowDialog() | Out-Null
$timer.Stop()
$state.closed = $true
Save-State
