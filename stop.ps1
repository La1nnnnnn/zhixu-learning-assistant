param([string]$PythonPath)
$ErrorActionPreference='Stop'
$python=& "$PSScriptRoot/find-python.ps1" -PythonPath $PythonPath
$python=[System.IO.Path]::GetFullPath($python)
# Read the same configuration as launch.py, including LEARNING_DATA_DIR.
# Print only the PID path; never print API configuration.
$pidInfo=& $python -c "import json,sys;sys.path.insert(0,sys.argv[1]);from config import DATA;print(json.dumps(str(DATA/'server.pid')))" $PSScriptRoot
if ($LASTEXITCODE -ne 0 -or !$pidInfo) {throw 'Unable to read the local service data directory.'}
# JSON keeps the native-command output ASCII even for Chinese Windows paths.
$pidPath=$pidInfo | ConvertFrom-Json
if (!(Test-Path -LiteralPath $pidPath)) {Write-Output 'No managed server PID found.';exit}
$serverPid=0
if (![int]::TryParse((Get-Content -LiteralPath $pidPath -Raw).Trim(),[ref]$serverPid) -or $serverPid -le 0) {throw 'Invalid managed server PID; no process was stopped.'}
$proc=Get-CimInstance Win32_Process -Filter "ProcessId=$serverPid"
$expected=Join-Path $PSScriptRoot 'server.py'
# launch.py creates exactly two command arguments: Python and this server.py.
# A substring alone could match a different script or a reused PID.
$expectedCommand='^\s*"?'+[regex]::Escape($python)+'"?\s+"?'+[regex]::Escape($expected)+'"?\s*$'
if ($proc -and $proc.CommandLine -and $proc.CommandLine -match $expectedCommand) {
    Stop-Process -Id $serverPid
    Remove-Item -LiteralPath $pidPath
    Write-Output 'Local learning service stopped.'
} elseif (!$proc) {Remove-Item -LiteralPath $pidPath;Write-Output 'Service is already stopped.'}
else {throw 'PID no longer belongs to this application; no process was stopped.'}
