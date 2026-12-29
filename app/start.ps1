param([string]$PythonPath,[switch]$NoBrowser,[switch]$NonInteractive,[switch]$SelfCheck,[string]$LabName)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($SelfCheck) {
    try {
        $scriptFile=Join-Path $PSScriptRoot 'local_check.py'
        if (!(Test-Path -LiteralPath $scriptFile -PathType Leaf)) {throw 'missing checker'}
        $python=Join-Path $PSScriptRoot '..\_runtime\python.exe'
        if (!(Test-Path -LiteralPath $python -PathType Leaf) -or !(Test-Path -LiteralPath "$PSScriptRoot/../tools/offline.py")) {
            $python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
        }
        $checkArgs=@('-B',$scriptFile)
        if ($LabName) {$checkArgs+=@('--lab',$LabName)}
        & $python @checkArgs
        if ($LASTEXITCODE -ne 0) {throw 'incomplete checks'}
        exit 0
    } catch {
        Write-Output 'Local check unavailable or interrupted. Previous results still apply. See LOCAL_RECOVERY.md.'
        exit 1
    }
}
try {
    $python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
    if (!(Test-Path -LiteralPath "$PSScriptRoot/runtime/flask")) {throw 'Local dependencies are missing. Run powershell -ExecutionPolicy Bypass -File .\setup.ps1 first.'}
    if (!(Test-Path -LiteralPath "$PSScriptRoot/.env")) {Copy-Item -LiteralPath "$PSScriptRoot/.env.example" -Destination "$PSScriptRoot/.env"}
    $launchArguments=@("$PSScriptRoot/launch.py")
    if ($NoBrowser) {$launchArguments+='--no-browser'}
    & $python @launchArguments
    if ($LASTEXITCODE -ne 0) {throw 'Startup failed. Check server.log in the configured data directory.'}
} catch {Write-Output 'Startup incomplete. For a read-only local check, open self-check.bat or see LOCAL_RECOVERY.md.';Write-Output $_.Exception.Message;if (!$NonInteractive) {Read-Host 'Press Enter to close'};exit 1}
