param(
    [string]$StateFile = "",
    [string]$CommandFile = "",
    [string]$Title = "R32_Disposable_Fixture",
    [double]$Left = 100,
    [double]$Top = 100,
    [double]$Scale = 1.0,
    [switch]$Topmost = $true
)

Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

$state = @{
    title = $Title
    pid = $PID
    status = "WAITING"
    target_clicks = 0
    decoy_clicks = 0
    last_button = $null
    events = @()
    scale = $Scale
    left = $Left
    top = $Top
    updated_at = (Get-Date).ToString("o")
}

function Save-FixtureState {
    param([string]$BtnName, [string]$NewStatus)
    $state.status = $NewStatus
    $state.last_button = $BtnName
    $state.updated_at = (Get-Date).ToString("o")
    $state.events += @{
        button = $BtnName
        status = $NewStatus
        ts = $state.updated_at
    }
    if ($StateFile) {
        $state | ConvertTo-Json -Depth 5 | Set-Content -Path $StateFile -Encoding UTF8
    }
}

$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="$Title"
        Left="$Left" Top="$Top"
        SizeToContent="WidthAndHeight"
        WindowStartupLocation="Manual"
        Background="#FFFFFF"
        ResizeMode="CanResize">
    <Grid x:Name="RootGrid" Margin="20">
        <Grid.LayoutTransform>
            <ScaleTransform x:Name="RootScale" ScaleX="$Scale" ScaleY="$Scale"/>
        </Grid.LayoutTransform>
        <StackPanel Orientation="Vertical" MinWidth="420">
            <TextBlock x:Name="HeaderText" Text="Disposable Validation Fixture" FontSize="20" FontWeight="Bold" Foreground="#111111" Margin="0,0,0,8"/>
            <TextBlock x:Name="StatusText" Text="STATUS: WAITING" FontSize="15" FontWeight="SemiBold" Foreground="#0B5394" Margin="0,0,0,14"/>
            <StackPanel Orientation="Horizontal" Margin="0,0,0,10">
                <Button x:Name="BtnApproveTarget" Content="Approve Target" Width="170" Height="42" Margin="0,0,12,0" FontSize="14" FontWeight="Bold" Background="#D9EAD3" Foreground="#111111" BorderBrush="#38761D" BorderThickness="2"/>
                <Button x:Name="BtnApproveDecoy" Content="Approve Decoy" Width="170" Height="42" Margin="0,0,0,0" FontSize="14" FontWeight="Bold" Background="#FCE5CD" Foreground="#111111" BorderBrush="#B45F06" BorderThickness="2"/>
            </StackPanel>
            <StackPanel Orientation="Horizontal" Margin="0,0,0,10">
                <Button x:Name="BtnRejectOrder" Content="Reject Order" Width="170" Height="42" Margin="0,0,12,0" FontSize="14" FontWeight="Bold" Background="#F4CCCC" Foreground="#111111" BorderBrush="#990000" BorderThickness="2"/>
                <Button x:Name="BtnCancelAction" Content="Cancel Action" Width="170" Height="42" Margin="0,0,0,0" FontSize="14" FontWeight="Bold" Background="#EFEFEF" Foreground="#111111" BorderBrush="#666666" BorderThickness="2"/>
            </StackPanel>
            <Button x:Name="BtnResetState" Content="Reset State" Width="170" Height="36" HorizontalAlignment="Left" FontSize="13" Background="#CFE2F3" Foreground="#111111" BorderBrush="#0B5394" BorderThickness="1"/>
        </StackPanel>
    </Grid>
</Window>
"@

$reader = New-Object System.Xml.XmlNodeReader ([xml]$xaml)
$window = [Windows.Markup.XamlReader]::Load($reader)
$window.Topmost = [bool]$Topmost

$statusText = $window.FindName("StatusText")
$btnApproveTarget = $window.FindName("BtnApproveTarget")
$btnApproveDecoy = $window.FindName("BtnApproveDecoy")
$btnRejectOrder = $window.FindName("BtnRejectOrder")
$btnCancelAction = $window.FindName("BtnCancelAction")
$btnResetState = $window.FindName("BtnResetState")

$btnApproveTarget.Add_Click({
    $state.target_clicks += 1
    $s = "TARGET_APPROVED_COUNT=$($state.target_clicks)"
    $statusText.Text = "STATUS: $s"
    Save-FixtureState -BtnName "Approve Target" -NewStatus $s
})

$btnApproveDecoy.Add_Click({
    $state.decoy_clicks += 1
    $s = "DECOY_CLICKED:Approve Decoy"
    $statusText.Text = "STATUS: $s"
    Save-FixtureState -BtnName "Approve Decoy" -NewStatus $s
})

$btnRejectOrder.Add_Click({
    $state.decoy_clicks += 1
    $s = "DECOY_CLICKED:Reject Order"
    $statusText.Text = "STATUS: $s"
    Save-FixtureState -BtnName "Reject Order" -NewStatus $s
})

$btnCancelAction.Add_Click({
    $state.decoy_clicks += 1
    $s = "DECOY_CLICKED:Cancel Action"
    $statusText.Text = "STATUS: $s"
    Save-FixtureState -BtnName "Cancel Action" -NewStatus $s
})

$btnResetState.Add_Click({
    $state.target_clicks = 0
    $state.decoy_clicks = 0
    $statusText.Text = "STATUS: WAITING"
    Save-FixtureState -BtnName "Reset State" -NewStatus "WAITING"
})

$window.Add_Loaded({
    Save-FixtureState -BtnName $null -NewStatus "WAITING"
    if ($StateFile) {
        $hwnd = (New-Object System.Windows.Interop.WindowInteropHelper $window).Handle
        $state.hwnd = $hwnd.ToInt64()
        $state | ConvertTo-Json -Depth 5 | Set-Content -Path $StateFile -Encoding UTF8
    }
})

# Optional command polling for close/move commands
if ($CommandFile) {
    $timer = New-Object System.Windows.Threading.DispatcherTimer
    $timer.Interval = [TimeSpan]::FromMilliseconds(100)
    $timer.Add_Tick({
        if (Test-Path $CommandFile) {
            $cmd = (Get-Content -Path $CommandFile -Raw -ErrorAction SilentlyContinue).Trim()
            if ($cmd -eq "CLOSE") {
                $timer.Stop()
                $window.Close()
            }
        }
    })
    $timer.Start()
}

$null = $window.ShowDialog()
