# Smoke test for the built launcher. Run only when preview is closed.
$ErrorActionPreference='Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot)
$root=(Get-Location).Path
function Get-PreviewWindow {
    Get-Process -Name pythonw -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -eq "$root\_runtime\pythonw.exe" -and $_.MainWindowTitle -like '知序 · 桌面体验版*'
    }
}
function Get-PreviewListener {
    [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
        Where-Object {$_.Port -eq 18756}
}
if ((Get-PreviewWindow) -or (Get-PreviewListener)) {throw 'Already open or port occupied'}
$exe="$root\知序.exe"
$watch=[Diagnostics.Stopwatch]::StartNew()
& $exe
do {
    Start-Sleep -Milliseconds 250
    $window=Get-PreviewWindow
} until ($window -or $watch.Elapsed.TotalSeconds -gt 65)
if (!$window){throw 'Window missing'}
$elapsed=$watch.Elapsed.TotalSeconds
$service=Get-CimInstance Win32_Process -Filter "ParentProcessId = $($window.Id) AND Name = 'python.exe'" |
    Where-Object {$_.ExecutablePath -eq "$root\_runtime\python.exe" -and $_.CommandLine -like '*desktop\start_server.py*desktop_preview*--desktop*'}
if (!$service){throw 'No matching backend'}
$before=Invoke-RestMethod -Uri 'http://127.0.0.1:18756/api/health' -NoProxy
if (!$before.worker_ready -or !$before.model_ready) {throw 'Health mismatch'}
& $exe
Start-Sleep -Seconds 3
$another=@(Get-PreviewWindow)
if ($another.Count -ne 1 -or $another[0].Id -ne $window.Id){throw 'Duplicate'}
$after=Invoke-RestMethod -Uri 'http://127.0.0.1:18756/api/health' -NoProxy
if ($before.instance_id -ne $after.instance_id){throw 'Service changed'}
if (!$window.CloseMainWindow() -or !$window.WaitForExit(30000)){throw 'Close failed'}
Start-Sleep -Seconds 1
if ((Get-Process -Id $service.ProcessId -ErrorAction SilentlyContinue) -or (Get-PreviewListener)){throw 'Service still alive'}
$result=[ordered]@{start_seconds=[math]::Round($elapsed,1);double_start='same window';backend_exited=$true;port_released=$true}
$result | ConvertTo-Json | Tee-Object -FilePath "$root\validation\desktop_exe_$(Get-Date -Format yyyyMMdd_HHmmss).json"
