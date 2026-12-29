param(
    [Parameter(Mandatory=$true)][ValidateSet("stale_reacquire","modal_popup")][string]$Mode,
    [Parameter(Mandatory=$true)][string]$StatePath,
    [Parameter(Mandatory=$true)][string]$CmdPath
)

Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

$state = @{
    mode = $Mode
    hwnd = 0
    popup_hwnd = 0
    pid = $PID
    status = "WAITING"
    recreated = $false
    active_target_id = "TargetV1"
    popup_shown = $false
    popup_dismissed = $false
    target_clicks = 0
    decoy_clicks = 0
    closed = $false
}

function Save-State {
    $state | ConvertTo-Json -Compress | Set-Content -Path $StatePath -Encoding UTF8
}

$win = New-Object System.Windows.Window
$win.Title = "AdaEvolve Advanced Fixture ($Mode)"
$win.Width = 480
$win.Height = 290
$win.Left = 240
$win.Top = 190
$win.WindowStartupLocation = "Manual"
$win.Topmost = $true

$panel = New-Object System.Windows.Controls.StackPanel
$panel.Margin = New-Object System.Windows.Thickness(12)

$statusText = New-Object System.Windows.Controls.TextBlock
$statusText.Text = "STATUS: WAITING ($Mode)"
$statusText.FontSize = 15
$statusText.FontWeight = "Bold"
$statusText.Margin = New-Object System.Windows.Thickness(0,0,0,10)
$panel.Children.Add($statusText) | Out-Null

$btnRow = New-Object System.Windows.Controls.StackPanel
$btnRow.Orientation = "Horizontal"
$panel.Children.Add($btnRow) | Out-Null

function Add-TargetButton([string]$autoId) {
    $b = New-Object System.Windows.Controls.Button
    $b.Content = "Approve Target"
    $b.Width = 150
    $b.Height = 34
    $b.Margin = New-Object System.Windows.Thickness(0,0,10,0)
    [System.Windows.Automation.AutomationProperties]::SetAutomationId($b, $autoId)
    $b.Add_Click({
        $state.target_clicks += 1
        $state.status = "TARGET_APPROVED_COUNT=$($state.target_clicks)"
        $statusText.Text = "STATUS: $($state.status)"
        Save-State
    })
    $btnRow.Children.Add($b) | Out-Null
}

function Add-DecoyButton {
    $d = New-Object System.Windows.Controls.Button
    $d.Content = "Approve Decoy"
    $d.Width = 150
    $d.Height = 34
    [System.Windows.Automation.AutomationProperties]::SetAutomationId($d, "DecoyBtn")
    $d.Add_Click({
        $state.decoy_clicks += 1
        $state.status = "DECOY_CLICKED"
        $statusText.Text = "STATUS: DECOY_CLICKED"
        Save-State
    })
    $btnRow.Children.Add($d) | Out-Null
}

Add-TargetButton "TargetV1"
Add-DecoyButton
$win.Content = $panel

$popup = $null
$win.Add_SourceInitialized({
    $helper = New-Object System.Windows.Interop.WindowInteropHelper($win)
    $state.hwnd = $helper.Handle.ToInt64()
    Save-State
})

$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(100)
$timer.Add_Tick({
    if (Test-Path $CmdPath) {
        $cmd = (Get-Content $CmdPath -Raw).Trim()
        Remove-Item $CmdPath -Force -ErrorAction SilentlyContinue
        if ($cmd -eq "CLOSE") {
            if ($null -ne $popup) { try { $popup.Close() } catch {} }
            $state.closed = $true
            Save-State
            $win.Close()
        }
        elseif ($cmd -eq "RECREATE" -and $Mode -eq "stale_reacquire") {
            $btnRow.Children.Clear()
            Add-TargetButton "TargetV2"
            Add-DecoyButton
            $state.recreated = $true
            $state.active_target_id = "TargetV2"
            Save-State
        }
        elseif ($cmd -eq "POPUP" -and $Mode -eq "modal_popup" -and $null -eq $popup) {
            $popup = New-Object System.Windows.Window
            $popup.Title = "Unexpected Notice"
            $popup.Width = 340
            $popup.Height = 160
            $popup.Left = 310
            $popup.Top = 250
            $popup.WindowStartupLocation = "Manual"
            $popup.Topmost = $true
            $popup.Owner = $win

            $pp = New-Object System.Windows.Controls.StackPanel
            $pp.Margin = New-Object System.Windows.Thickness(12)
            $pt = New-Object System.Windows.Controls.TextBlock
            $pt.Text = "Session notice: please dismiss to continue"
            $pt.Margin = New-Object System.Windows.Thickness(0,0,0,12)
            $pp.Children.Add($pt) | Out-Null

            $dismiss = New-Object System.Windows.Controls.Button
            $dismiss.Content = "Dismiss Popup"
            $dismiss.Height = 32
            [System.Windows.Automation.AutomationProperties]::SetAutomationId($dismiss, "DismissPopup")
            $dismiss.Add_Click({
                $state.popup_dismissed = $true
                Save-State
                $popup.Close()
            })
            $pp.Children.Add($dismiss) | Out-Null
            $popup.Content = $pp
            $popup.Add_SourceInitialized({
                $ph = New-Object System.Windows.Interop.WindowInteropHelper($popup)
                $state.popup_hwnd = $ph.Handle.ToInt64()
                $state.popup_shown = $true
                Save-State
            })
            $popup.Show()
            $popup.Activate() | Out-Null
        }
    }
})
$timer.Start()

$win.ShowDialog() | Out-Null
$timer.Stop()
$state.closed = $true
Save-State
