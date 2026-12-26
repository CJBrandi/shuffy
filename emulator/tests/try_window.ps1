# Opens the built app on Windows, uses the dial with the real mouse, and looks at the pixels. For the GitHub job.
param([string]$app)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class Win {
    public struct Rect { public int L, T, R, B; }
    public struct Point { public int X, Y; }
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr w, out Rect r);
    [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr w, ref Point p);
    [DllImport("user32.dll")] public static extern bool MoveWindow(IntPtr w, int x, int y, int width, int height, bool draw);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr w);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint what, int x, int y, int data, UIntPtr more);
}
"@
$emu = "$app/emu.cmd"
function Status { $s = (& $emu status) -join " "; Write-Host $s; $s }
function Volume { [int]((Status) -replace ".* at (\d+).*", '$1') }
function Shoot($name) {
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    [System.Drawing.Graphics]::FromImage($picture).CopyFromScreen(0, 0, 0, 0, $picture.Size)
    $picture.Save("$app/../$name.png")
    $picture
}
function Knob {     # the middle of the dial on the screen: the picture keeps its shape in the middle of the window
    $r = New-Object Win+Rect; $p = New-Object Win+Point
    [void][Win]::GetClientRect($window, [ref]$r); [void][Win]::ClientToScreen($window, [ref]$p)
    $f = [Math]::Min($r.R / 915, $r.B / 742)
    [pscustomobject]@{ X = [int]($p.X + ($r.R - 915 * $f) / 2 + 744.7 * $f); Y = [int]($p.Y + ($r.B - 742 * $f) / 2 + 361.6 * $f) }
}
function Check($name) {
    Start-Sleep 2
    $k = Knob; $c = (Shoot $name).GetPixel($k.X, $k.Y)
    Write-Host "$name dial at $($k.X),$($k.Y) is $($c.R),$($c.G),$($c.B)"
    if ([Math]::Abs($c.R - 239) + [Math]::Abs($c.G - 106) + [Math]::Abs($c.B - 31) -gt 40) { throw "$name does not show the dial" }
}
function Until($text) {
    foreach ($i in 1..40) { $s = (& $emu see) -join " | "; if ($s -match $text) { Write-Host $s; return }; Start-Sleep -Milliseconds 500 }
    throw "'$text' did not appear. On the screen: $s"
}
function Loudness { if ((Status) -notmatch "at (-[\d.]+) dB") { throw "no loudness" }; [double]$Matches[1] }
function Scroll($notches) {     # down is to the right, as in lists
    $k = Knob; [void][Win]::SetCursorPos($k.X, $k.Y); Start-Sleep 1
    1..$notches | ForEach-Object { [Win]::mouse_event(0x0800, 0, 0, -120, [UIntPtr]::Zero); Start-Sleep -Milliseconds 100 }
    Start-Sleep 2
}
function Press($ms) { [Win]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds $ms; [Win]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero) }
& $emu boot player      # first the old player, which plays at once
& $emu stop
Start-Process "$app/shuffy emulator.exe"
Start-Sleep 12
try {
    $process = Get-Process pythonw | Where-Object MainWindowTitle -eq "shuffy emulator"
    if (-not $process) { throw "the window did not open" }
    $window = $process.MainWindowHandle
    [void][Win]::SetForegroundWindow($window)
    Check "window"
    $before = Volume
    Scroll 4
    if ((Volume) -le $before) { throw "scrolling over the dial did not turn it" }
    Press 600
    Start-Sleep 3
    if ((Status) -notmatch "music pause") { throw "pressing the dial did nothing" }
    & $emu boot os
    Until "Shuffle"
    Press 100
    Until "30%"
    $before = Loudness
    Scroll 4
    if ((Loudness) -le $before) { throw "scrolling over the dial did not make Shuffy OS louder" }
    Until "38%"
    Shoot "window-os" | Out-Null
    [void][Win]::SetCursorPos(1, 1)
    [void][Win]::MoveWindow($window, 40, 20, 560, 620, $true)
    Check "window-resized"
    $start = (Get-Process python*); $start | Format-Table Id, CPU, @{n="MB"; e={[int]($_.PrivateMemorySize64 / 1MB)}} | Out-Host
    Start-Sleep 15
    Get-Process python* | Format-Table Id, CPU | Out-Host
} finally {
    Get-Content "$HOME/.shuffy-emulator/window-errors.txt", "$HOME/.shuffy-emulator/device-errors.txt" -ErrorAction SilentlyContinue
    & $emu stop
}
