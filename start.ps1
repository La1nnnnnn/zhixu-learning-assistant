param([string]$PythonPath,[switch]$NoBrowser,[switch]$NonInteractive)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
try {
    $python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
    if (!(Test-Path -LiteralPath "$PSScriptRoot/runtime/flask")) {throw 'Local dependencies are missing. Run powershell -ExecutionPolicy Bypass -File .\setup.ps1 first.'}
    if (!(Test-Path -LiteralPath "$PSScriptRoot/.env")) {Copy-Item -LiteralPath "$PSScriptRoot/.env.example" -Destination "$PSScriptRoot/.env"}
    $launchArguments=@("$PSScriptRoot/launch.py")
    if ($NoBrowser) {$launchArguments+='--no-browser'}
    & $python @launchArguments
    if ($LASTEXITCODE -ne 0) {throw 'Startup failed. Check server.log in the configured data directory.'}
} catch {Write-Output $_.Exception.Message;if (!$NonInteractive) {Read-Host 'Press Enter to close'};exit 1}
