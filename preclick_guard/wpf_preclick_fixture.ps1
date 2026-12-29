param(
    [Parameter(Mandatory=$true)][string]$StatePath,
    [Parameter(Mandatory=$true)][string]$CmdPath
)

Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

$state = @{
    hwnd = 0
    old_hwnd = 0
    overlay_hwnd = 0
    ext_overlay_hwnd = 0
    ext_overlay_pid = 0
    defocus_hwnd = 0
    pid = $PID
    status = "WAITING"
    target_id = "TargetBtn"
    decoy_id = "DecoyBtn"
    target_enabled = $true
    swapped = $false
    swap_visible = $false
    overlay_visible = $false
    ext_overlay_visible = $false
    disable_visible = $false
    move_visible = $false
    window_replaced = $false
    focus_changed = $false
    dpi_scale_visible = $false
    target_clicks = 0
    decoy_clicks = 0
    overlay_clicks = 0
    ext_overlay_clicks = 0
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
$win.Width = 520
$win.Height = 340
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

$script:overlayWin = $null
$script:defocusWin = $null
$script:replacementWin = $null
$script:extOverlayProc = $null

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

function Get-TargetScreenRectDips {
    $win.UpdateLayout()
    $ps = [System.Windows.PresentationSource]::FromVisual($targetBtn)
    $topLeftDev = $targetBtn.PointToScreen((New-Object System.Windows.Point(0, 0)))
    $botRightDev = $targetBtn.PointToScreen((New-Object System.Windows.Point($targetBtn.ActualWidth, $targetBtn.ActualHeight)))
    if ($null -ne $ps -and $null -ne $ps.CompositionTarget) {
        $m = $ps.CompositionTarget.TransformFromDevice
        $tl = $m.Transform($topLeftDev)
        $br = $m.Transform($botRightDev)
    } else {
        $tl = $topLeftDev
        $br = $botRightDev
    }
    return @{ Left = $tl.X; Top = $tl.Y; Right = $br.X; Bottom = $br.Y }
}

function Show-OverlayOverTarget {
    if ($null -ne $script:overlayWin) { return }
    $r = Get-TargetScreenRectDips

    $ov = New-Object System.Windows.Window
    $ov.Title = "Fixture Overlay"
    $ov.WindowStyle = "None"
    $ov.ResizeMode = "NoResize"
    $ov.ShowInTaskbar = $false
    $ov.WindowStartupLocation = "Manual"
    $ov.Topmost = $true
    $ov.Owner = $win
    $pad = 12
    $ov.Left = $r.Left - $pad
    $ov.Top = $r.Top - $pad
    $ov.Width = [Math]::Max(80, ($r.Right - $r.Left) + 2 * $pad)
    $ov.Height = [Math]::Max(40, ($r.Bottom - $r.Top) + 2 * $pad)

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

function Show-ExternalOverlay {
    if ($null -ne $script:extOverlayProc) { return }
    $r = Get-TargetScreenRectDips
    $pad = 12
    $left = [int][Math]::Round($r.Left - $pad)
    $top = [int][Math]::Round($r.Top - $pad)
    $width = [int][Math]::Max(80, [Math]::Round(($r.Right - $r.Left) + 2 * $pad))
    $height = [int][Math]::Max(40, [Math]::Round(($r.Bottom - $r.Top) + 2 * $pad))
    $extState = "$StatePath.ext.json"
    $extScript = @"
Add-Type -AssemblyName PresentationFramework
`$ov = New-Object System.Windows.Window
`$ov.Title = 'External Overlay'
`$ov.WindowStyle = 'None'
`$ov.ResizeMode = 'NoResize'
`$ov.ShowInTaskbar = `$false
`$ov.WindowStartupLocation = 'Manual'
`$ov.Topmost = `$true
`$ov.Left = $left
`$ov.Top = $top
`$ov.Width = $width
`$ov.Height = $height
`$b = New-Object System.Windows.Controls.Button
`$b.Content = 'External Blocker'
`$b.Background = [System.Windows.Media.Brushes]::Crimson
`$b.Foreground = [System.Windows.Media.Brushes]::White
[System.Windows.Automation.AutomationProperties]::SetAutomationId(`$b, 'ExtOverlayBtn')
`$ov.Content = `$b
`$ov.Add_SourceInitialized({
    `$h = (New-Object System.Windows.Interop.WindowInteropHelper(`$ov)).Handle.ToInt64()
    @{ ext_hwnd = `$h; ext_pid = `$PID } | ConvertTo-Json -Compress | Set-Content -Path '$extState' -Encoding UTF8
})
`$ov.ShowDialog() | Out-Null
"@
    $encoded = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($extScript))
    $script:extOverlayProc = Start-Process -FilePath "powershell.exe" -ArgumentList "-NoProfile","-ExecutionPolicy","Bypass","-STA","-EncodedCommand",$encoded -PassThru
    $deadline = (Get-Date).AddSeconds(6)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path $extState) {
            try {
                $info = Get-Content $extState -Raw | ConvertFrom-Json
                if ($info.ext_hwnd -ne 0) {
                    $state.ext_overlay_hwnd = [int64]$info.ext_hwnd
                    $state.ext_overlay_pid = [int]$info.ext_pid
                    $state.ext_overlay_visible = $true
                    $state.layout_seq += 1
                    $state.status = "EXT_OVERLAY_SHOWN"
                    Save-State
                    return
                }
            } catch {}
        }
        Start-Sleep -Milliseconds 20
    }
}

function Replace-Window {
    if ($null -ne $script:replacementWin) { return }
    $state.old_hwnd = $state.hwnd
    $nw = New-Object System.Windows.Window
    $nw.Title = "PreClick Guard Fixture (Replaced)"
    $nw.Width = $win.Width
    $nw.Height = $win.Height
    $nw.Left = $win.Left
    $nw.Top = $win.Top
    $nw.WindowStartupLocation = "Manual"
    $nw.Topmost = $true

    $np = New-Object System.Windows.Controls.StackPanel
    $np.Margin = New-Object System.Windows.Thickness(12)
    $nt = New-Object System.Windows.Controls.TextBlock
    $nt.Text = "STATUS: REPLACED"
    $nt.FontSize = 15
    $nt.FontWeight = "Bold"
    $np.Children.Add($nt) | Out-Null

    $nb = New-Object System.Windows.Controls.Button
    $nb.Content = "Approve Target"
    $nb.Width = 150
    $nb.Height = 40
    [System.Windows.Automation.AutomationProperties]::SetAutomationId($nb, "TargetBtn")
    $nb.Add_Click({
        $state.target_clicks += 1
        $state.status = "TARGET_CLICKED_COUNT=$($state.target_clicks)"
        Save-State
    })
    $np.Children.Add($nb) | Out-Null
    $nw.Content = $np

    $nw.Add_SourceInitialized({
        $nh = New-Object System.Windows.Interop.WindowInteropHelper($nw)
        $state.hwnd = $nh.Handle.ToInt64()
        $state.window_replaced = $true
        $state.status = "WINDOW_REPLACED"
        Save-State
    })
    $script:replacementWin = $nw
    $nw.Show()
    $nw.Activate() | Out-Null
    $win.Hide()
}

function Shift-Focus {
    if ($null -ne $script:defocusWin) { return }
    $dw = New-Object System.Windows.Window
    $dw.Title = "Fixture Focus Thief"
    $dw.Width = 220
    $dw.Height = 100
    $dw.Left = $win.Left + $win.Width + 40
    $dw.Top = $win.Top
    $dw.WindowStartupLocation = "Manual"
    $dw.Topmost = $true
    $dw.Content = "Focus moved here"
    $dw.Add_SourceInitialized({
        $dh = New-Object System.Windows.Interop.WindowInteropHelper($dw)
        $state.defocus_hwnd = $dh.Handle.ToInt64()
        $state.focus_changed = $true
        $state.status = "FOCUS_CHANGED"
        Save-State
    })
    $script:defocusWin = $dw
    $dw.Show()
    $dw.Activate() | Out-Null
}

function Cleanup-Extra {
    if ($null -ne $script:overlayWin) { try { $script:overlayWin.Close() } catch {} }
    if ($null -ne $script:defocusWin) { try { $script:defocusWin.Close() } catch {} }
    if ($null -ne $script:replacementWin) { try { $script:replacementWin.Close() } catch {} }
    if ($null -ne $script:extOverlayProc) {
        try { if (-not $script:extOverlayProc.HasExited) { $script:extOverlayProc.Kill() } } catch {}
    }
    $extState = "$StatePath.ext.json"
    if (Test-Path $extState) { Remove-Item $extState -Force -ErrorAction SilentlyContinue }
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
            Cleanup-Extra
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
        elseif ($cmd -eq "EXT_OVERLAY") {
            Show-ExternalOverlay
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
        elseif ($cmd -eq "MOVE") {
            $targetBtn.Margin = New-Object System.Windows.Thickness(80, 90, 10, 0)
            $win.UpdateLayout()
            Confirm-AfterRender {
                $state.move_visible = $true
                $state.layout_seq += 1
                $state.status = "MOVED"
                $statusText.Text = "STATUS: MOVED"
                Save-State
            }
        }
        elseif ($cmd -eq "REPLACE_WIN") {
            Replace-Window
        }
        elseif ($cmd -eq "DEFOCUS") {
            Shift-Focus
        }
        elseif ($cmd -eq "DPI_SCALE") {
            $panel.LayoutTransform = New-Object System.Windows.Media.ScaleTransform(1.5, 1.5)
            $win.UpdateLayout()
            Confirm-AfterRender {
                $state.dpi_scale_visible = $true
                $state.layout_seq += 1
                $state.status = "DPI_SCALED"
                $statusText.Text = "STATUS: DPI_SCALED"
                Save-State
            }
        }
    }
})
$timer.Start()

$win.ShowDialog() | Out-Null
$timer.Stop()
Cleanup-Extra
$state.closed = $true
Save-State
