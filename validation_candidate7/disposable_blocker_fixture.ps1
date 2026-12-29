param([string]$StateFile, [string]$CommandFile)
Add-Type -AssemblyName PresentationFramework
$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Title="R7_Blocker_Fixture" Left="200" Top="200" Width="460" Height="180" WindowStartupLocation="Manual" Background="#FFFFFF">
  <StackPanel Margin="24">
    <TextBlock Text="Security check" FontSize="22" FontWeight="Bold" Foreground="#990000"/>
    <TextBlock Text="Verify you are human to continue" FontSize="16" Margin="0,10,0,0" Foreground="#111111"/>
  </StackPanel>
</Window>
"@
$w = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader ([xml]$xaml)))
$w.Topmost = $true
$w.Add_Loaded({
  $hwnd = (New-Object System.Windows.Interop.WindowInteropHelper $w).Handle.ToInt64()
  @{hwnd=$hwnd; status="WAITING"} | ConvertTo-Json | Set-Content -Path $StateFile -Encoding UTF8
})
$t = New-Object System.Windows.Threading.DispatcherTimer
$t.Interval = [TimeSpan]::FromMilliseconds(100)
$t.Add_Tick({ if (Test-Path $CommandFile) { if ((Get-Content $CommandFile -Raw).Trim() -eq "CLOSE") { $t.Stop(); $w.Close() } } })
$t.Start()
$null = $w.ShowDialog()
